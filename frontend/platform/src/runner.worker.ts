// Runs one program of the student with Python in the browser, away from the page.
// The page stops this worker when a program runs too long, and uses a new one for the next run.

import { loadPyodide } from "pyodide";
import RUN from "../python/run.py?raw";

export type FromRunner =
  | { type: "ready" }
  | { type: "out"; stream: "stdout" | "stderr"; text: string }
  | { type: "end"; code: number; error: string };

const post = (m: FromRunner) => self.postMessage(m);

async function start(indexURL: string) {
  const py = await loadPyodide({ indexURL });
  py.FS.writeFile("/run.py", RUN);
  py.runPython("import sys; sys.path.insert(0, '/'); from run import run");

  // The program can reach JavaScript (`import js`). It must not reach the network or the storage of
  // this site from there.
  for (const name of [
    "fetch", "XMLHttpRequest", "WebSocket", "WebTransport", "EventSource", "Worker",
    "importScripts", "indexedDB", "caches", "BroadcastChannel", "navigator",
  ]) Object.defineProperty(self, name, { value: undefined, configurable: false });

  self.onmessage = ({ data }: MessageEvent<{ source: string; stdin: string }>) => {
    // Written in pieces of a few characters; sent about 20 times a second.
    const waiting = { stdout: "", stderr: "" };
    let sent = 0;
    const flush = () => {
      for (const stream of ["stdout", "stderr"] as const) {
        if (waiting[stream]) post({ type: "out", stream, text: waiting[stream] });
        waiting[stream] = "";
      }
      sent = performance.now();
    };
    const writer = (stream: "stdout" | "stderr") => {
      const decoder = new TextDecoder();
      return (bytes: Uint8Array) => {
        waiting[stream] += decoder.decode(bytes, { stream: true });
        if (performance.now() - sent > 50) flush();
        return bytes.length;
      };
    };
    py.setStdout({ write: writer("stdout"), isatty: false });
    py.setStderr({ write: writer("stderr"), isatty: false });
    const lines = data.stdin ? data.stdin.replace(/\n$/, "").split("\n") : [];
    py.setStdin({ stdin: () => lines.shift() ?? null, isatty: false });

    py.FS.mkdirTree("/home/student");
    py.FS.chdir("/home/student");
    py.FS.writeFile("main.py", data.source);
    const result = py.runPython("tuple(run('main.py'))");
    const [code, error] = result.toJs();
    flush();
    post({ type: "end", code, error });
  };
  post({ type: "ready" });
}

self.onmessage = ({ data }: MessageEvent<{ indexURL: string }>) => void start(data.indexURL);
