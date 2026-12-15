const { app, BrowserWindow, dialog } = require("electron");
const path = require("path");
const fs = require("fs");
const http = require("http");
const { spawn, spawnSync } = require("child_process");

let apiProcess = null;
let apiLogStream = null;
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

function startLocalApi() {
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
  if (!fs.existsSync(currentDatabase) && fs.existsSync(workspaceDatabase)) {
    fs.copyFileSync(workspaceDatabase, currentDatabase);
  }
  const environment = {
    ...process.env,
    PYTHONPATH: backendDirectory,
    SKEMTRON_DATABASE_URL: `sqlite:///${databasePath}`,
    SKEMTRON_ENVIRONMENT: "local",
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

  let command;
  let args;
  if (packagedBackend && fs.existsSync(packagedBackend)) {
    command = packagedBackend;
    args = [];
  } else {
    const pythonLaunchers = getPythonLaunchers();
    const migrationErrors = [];
    let migrated = false;
    let migrationPython = null;
    for (const [python, prefixArgs] of pythonLaunchers) {
      const migration = spawnSync(
        python,
        [...prefixArgs, "-m", "alembic", "-c", path.join(backendDirectory, "alembic.ini"), "upgrade", "head"],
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
      "--port", "8000",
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
  return waitForApi();
}

function waitForApi() {
  return new Promise((resolve, reject) => {
    let attempts = 0;
    const check = () => {
      const request = http.get("http://127.0.0.1:8000/api/health", (response) => {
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

function serveWebDirectory(directory) {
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
        response.writeHead(200, { "Content-Type": contentTypes[extension] || "application/octet-stream" });
        response.end(content);
      });
    });
    server.once("error", reject);
    server.listen(4174, "127.0.0.1", () => resolve(server));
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
    try {
      await serveWebDirectory(webDirectory);
      await window.loadURL("http://127.0.0.1:4174/");
    } catch {
      await window.loadFile(builtIndex);
    }
  } else {
    window.loadURL(process.env.SKEMTRON_WEB_URL || "http://127.0.0.1:5173");
  }
}

app.whenReady().then(async () => {
  if (!hasSingleInstanceLock) return;
  try {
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
    app.quit();
  }
});
