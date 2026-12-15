const { app, BrowserWindow } = require("electron");
const path = require("path");
const fs = require("fs");
const http = require("http");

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

app.whenReady().then(() => {
  createWindow();
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});
