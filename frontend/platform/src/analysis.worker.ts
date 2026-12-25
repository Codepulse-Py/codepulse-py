// Runs the project's own detectors, episodes and hint ladder (Python) in the browser.
// These are the files of the server version, not a copy: see docs/platform.md.

import { loadPyodide } from "pyodide";

const files = import.meta.glob<string>(
  [
    "../../../detectors/*.py",
    "../../../replay/{__init__,engine,progsnap}.py",
    "../../../features/{__init__,states,windows}.py",
    "../../../annotation/{__init__,codebook,content,moves,packet}.py",
    "../../../mining/{__init__,episodes}.py",
    "../../../models/{__init__,fusion_v2}.py",
    "../../../backend/__init__.py",
    "../../../backend/app/{__init__,convert}.py",
    "../../../backend/worker/{__init__,analysis,hints,ladder}.py",
    "../python/page.py",
  ],
  { query: "?raw", import: "default", eager: true },
);

type Method = "feed" | "look" | "help";
export interface ToAnalysis {
  id: number;
  method: Method;
  args: (string | number)[];
}

async function start(indexURL: string) {
  const py = await loadPyodide({ indexURL });
  for (const [path, text] of Object.entries(files)) {
    const to = `/codepulse/${path.replace(/^(\.\.\/)+(python\/)?/, "")}`;
    py.FS.mkdirTree(to.slice(0, to.lastIndexOf("/")));
    py.FS.writeFile(to, text);
  }
  const page = py.runPython(
    "import sys; sys.path.insert(0, '/codepulse'); from page import Page; Page()",
  );
  self.onmessage = ({ data }: MessageEvent<ToAnalysis>) => {
    try {
      self.postMessage({ id: data.id, value: page[data.method](...data.args) });
    } catch (e) {
      self.postMessage({ id: data.id, error: String(e) });
    }
  };
  self.postMessage({ id: 0 });
}

self.onmessage = ({ data }: MessageEvent<{ indexURL: string }>) => void start(data.indexURL);
