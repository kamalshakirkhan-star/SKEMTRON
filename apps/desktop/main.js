const { app, BrowserWindow, dialog } = require("electron");
const path = require("path");
const fs = require("fs");
const http = require("http");
const net = require("net");
const { spawn, spawnSync } = require("child_process");

let apiProcess = null;
let apiLogStream = null;
let apiBaseUrl = "http://127.0.0.1:8000";
let apiPort = 8000;
let webPort = 4174;
let webServer = null;
const hasSingleInstanceLock = app.requestSingleInstanceLock();

if (!hasSingleInstanceLock) app.quit();

app.on("second-instance", () => {
  const window = BrowserWindow.getAllWindows()[0];
  if (!window) return;
  if (window.isMinimized()) window.restore();
  window.focus();
});

function getBackendDirectory() {
  if (app.isPackaged) {
    return path.join(process.resourcesPath, "backend-runtime", "SKEMTRONBackend");
  }
  if (process.resourcesPath) {
    const packagedBackend = path.join(process.resourcesPath, "backend");
    if (fs.existsSync(packagedBackend)) return packagedBackend;
  }
  return path.resolve(__dirname, "../../backend");
}

function getDataDirectory() {
  const dataDirectory = path.join(app.getPath("userData"), "data");
  fs.mkdirSync(dataDirectory, { recursive: true });
  return dataDirectory;
}

function getPythonLaunchers() {
  const localPython = path.join(__dirname, "..", "..", "backend", ".venv", "Scripts", "python.exe");
  const launchers = [];
  if (fs.existsSync(localPython)) launchers.push([localPython, []]);
  launchers.push(["py", ["-3.12"]], ["python", []]);
  return launchers;
}

function logApiOutput(stream, data) {
  if (apiLogStream) apiLogStream.write(data);
  if (stream === "stderr") process.stderr.write(data);
}

function findAvailablePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      if (!address || typeof address === "string") {
        server.close();
        reject(new Error("Unable to allocate a local application port"));
        return;
      }
      server.close((error) => {
        if (error) reject(error);
        else resolve(address.port);
      });
    });
  });
}

async function startLocalApi() {
  const backendDirectory = getBackendDirectory();
  const packagedBackend = app.isPackaged
    ? path.join(backendDirectory, "SKEMTRONBackend.exe")
    : null;
  if (
    (packagedBackend && !fs.existsSync(packagedBackend)) ||
    (!packagedBackend && !fs.existsSync(path.join(backendDirectory, "app", "main.py")))
  ) {
    throw new Error(`Backend files were not found at ${backendDirectory}`);
  }

  const dataDirectory = getDataDirectory();
  const databasePath = path.join(dataDirectory, "skemtron.db").replace(/\\/g, "/");
  const currentDatabase = path.join(dataDirectory, "skemtron.db");
  const workspaceDatabase = path.resolve(__dirname, "../../data/skemtron.db");
  const environment = {
    ...process.env,
    PYTHONPATH: backendDirectory,
    SKEMTRON_DATABASE_URL: `sqlite:///${databasePath}`,
    SKEMTRON_ENVIRONMENT: "local",
    SKEMTRON_API_PORT: String(apiPort),
    SKEMTRON_CORS_ORIGINS: JSON.stringify([
      "http://localhost:5173",
      "http://127.0.0.1:5173",
      `http://127.0.0.1:${webPort}`,
    ]),
  };
  if (app.isPackaged) {
    const tesseractDirectory = path.join(process.resourcesPath, "tesseract-runtime");
    environment.SKEMTRON_TESSERACT_CMD = path.join(tesseractDirectory, "tesseract.exe");
    environment.TESSDATA_PREFIX = path.join(tesseractDirectory, "tessdata");
  } else {
    const localTesseract = path.join(process.env.ProgramFiles || "C:\\Program Files", "Tesseract-OCR");
    if (fs.existsSync(path.join(localTesseract, "tesseract.exe"))) {
      environment.SKEMTRON_TESSERACT_CMD = path.join(localTesseract, "tesseract.exe");
      environment.TESSDATA_PREFIX = path.join(localTesseract, "tessdata");
    }
  }

  const logsDirectory = path.join(app.getPath("userData"), "logs");
  fs.mkdirSync(logsDirectory, { recursive: true });
  apiLogStream = fs.createWriteStream(path.join(logsDirectory, "backend.log"), { flags: "a" });

  const pythonLaunchers = getPythonLaunchers();
  if (
    !app.isPackaged &&
    !fs.existsSync(currentDatabase) &&
    fs.existsSync(workspaceDatabase)
  ) {
    let copied = false;
    const copyErrors = [];
    for (const [python, prefixArgs] of pythonLaunchers) {
      const copy = spawnSync(
        python,
        [
          ...prefixArgs,
          "-c",
          "from app.database import copy_verified_database; import sys; copy_verified_database(sys.argv[1], sys.argv[2])",
          workspaceDatabase,
          currentDatabase,
        ],
        {
          cwd: backendDirectory,
          env: environment,
          windowsHide: true,
          timeout: 30000,
          encoding: "utf8",
        },
      );
      if (copy.status === 0) {
        copied = true;
        break;
      }
      copyErrors.push(copy.error?.message || copy.stderr || "Database copy failed without details");
    }
    if (!copied) {
      throw new Error(`The existing workspace database could not be copied safely:\n${copyErrors.join("\n")}`);
    }
  }

  let command;
  let args;
  if (packagedBackend && fs.existsSync(packagedBackend)) {
    command = packagedBackend;
    args = [];
  } else {
    const migrationErrors = [];
    let migrated = false;
    let migrationPython = null;
    for (const [python, prefixArgs] of pythonLaunchers) {
      const migration = spawnSync(
        python,
        [
          ...prefixArgs,
          "-c",
          "from app.migration_runner import upgrade_database; import sys; upgrade_database(sys.argv[1])",
          path.join(backendDirectory, "alembic.ini"),
        ],
        {
          cwd: backendDirectory,
          env: environment,
          windowsHide: true,
          timeout: 30000,
          encoding: "utf8",
        },
      );
      if (migration.status === 0) {
        migrated = true;
        migrationPython = [python, prefixArgs];
        break;
      }
      migrationErrors.push(migration.error?.message || migration.stderr || "Migration failed without details");
    }
    if (!migrated) {
      const details = migrationErrors.join("\n");
      apiLogStream.write(`\nDatabase migrations could not run:\n${details}\n`);
      throw new Error(`Database migrations could not run:\n${details}`);
    }
    const [python, prefixArgs] = migrationPython;
    command = python;
    args = [
      ...prefixArgs,
      "-m", "uvicorn", "app.main:app",
      "--app-dir", backendDirectory,
      "--host", "127.0.0.1",
      "--port", String(apiPort),
    ];
  }

  apiLogStream.write(`\n[${new Date().toISOString()}] Starting local API: ${command} ${args.join(" ")}\n`);
  apiProcess = spawn(command, args, {
    cwd: backendDirectory,
    env: environment,
    windowsHide: true,
    stdio: ["ignore", "pipe", "pipe"],
  });
  apiProcess.stdout.on("data", (data) => logApiOutput("stdout", data));
  apiProcess.stderr.on("data", (data) => logApiOutput("stderr", data));
  apiProcess.on("error", (error) => apiLogStream.write(`\nAPI process error: ${error.stack || error}\n`));
  apiProcess.on("exit", (code, signal) => {
    apiLogStream?.write(`\nAPI process exited with code ${code}, signal ${signal}\n`);
  });
  return waitForApi(apiPort);
}

function waitForApi(port) {
  return new Promise((resolve, reject) => {
    let attempts = 0;
    const check = () => {
      const request = http.get(`http://127.0.0.1:${port}/api/health`, (response) => {
        response.resume();
        if (response.statusCode === 200) resolve();
        else {
          attempts += 1;
          if (attempts >= 40) reject(new Error(`API health check returned HTTP ${response.statusCode}`));
          else setTimeout(check, 500);
        }
      });
      request.once("error", () => {
        attempts += 1;
        if (attempts >= 40 || (apiProcess && apiProcess.exitCode !== null)) {
          reject(new Error("Local API did not become healthy. See the backend log for details."));
        } else setTimeout(check, 500);
      });
      request.setTimeout(1000, () => request.destroy());
    };
    check();
  });
}

function serveWebDirectory(directory, port) {
  return new Promise((resolve, reject) => {
    const server = http.createServer((request, response) => {
      const requestPath = decodeURIComponent((request.url || "/").split("?")[0]);
      let filePath = path.join(directory, requestPath === "/" ? "index.html" : requestPath);
      if (!filePath.startsWith(directory)) {
        response.writeHead(403);
        response.end("Forbidden");
        return;
      }
      if (!fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
        filePath = path.join(directory, "index.html");
      }
      const extension = path.extname(filePath).toLowerCase();
      const contentTypes = {
        ".html": "text/html",
        ".js": "text/javascript",
        ".css": "text/css",
        ".json": "application/json",
        ".webmanifest": "application/manifest+json",
        ".svg": "image/svg+xml",
      };
      fs.readFile(filePath, (error, content) => {
        if (error) {
          response.writeHead(404);
          response.end("Not found");
          return;
        }
        response.writeHead(200, {
          "Content-Type": contentTypes[extension] || "application/octet-stream",
          "Cache-Control": "no-store",
        });
        response.end(content);
      });
    });
    server.once("error", reject);
    server.listen(port, "127.0.0.1", () => resolve(server));
  });
}

async function createWindow() {
  const window = new BrowserWindow({
    width: 1280,
    height: 800,
    icon: path.join(__dirname, "assets", "medical-cross.png"),
    minWidth: 390,
    minHeight: 640,
    title: "SKEMTRON Pharmacy Management System",
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  const builtIndex = process.resourcesPath
    ? path.join(process.resourcesPath, "web/dist/index.html")
    : path.resolve(__dirname, "../web/dist/index.html");
  if (fs.existsSync(builtIndex)) {
    const webDirectory = path.dirname(builtIndex);
    webServer = await serveWebDirectory(webDirectory, webPort);
    const query = new URLSearchParams({ api: apiBaseUrl });
    await window.loadURL(`http://127.0.0.1:${webPort}/?${query}`);
  } else {
    const webUrl = new URL(process.env.SKEMTRON_WEB_URL || "http://127.0.0.1:5173");
    webUrl.searchParams.set("api", apiBaseUrl);
    await window.loadURL(webUrl.toString());
  }
}

app.whenReady().then(async () => {
  if (!hasSingleInstanceLock) return;
  try {
    apiPort = await findAvailablePort();
    do {
      webPort = await findAvailablePort();
    } while (webPort === apiPort);
    apiBaseUrl = `http://127.0.0.1:${apiPort}`;
    await startLocalApi();
  } catch (error) {
    const logPath = path.join(app.getPath("userData"), "logs", "backend.log");
    await dialog.showMessageBox({
      type: "error",
      title: "SKEMTRON could not start its local service",
      message: "The application is open, but patient and supplier data cannot be saved until the local service starts.",
      detail: `${error.message}\n\nLog: ${logPath}`,
    });
  }
  await createWindow();
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") {
    if (apiProcess && !apiProcess.killed) apiProcess.kill();
    if (apiLogStream) apiLogStream.end();
    if (webServer) webServer.close();
    app.quit();
  }
});
