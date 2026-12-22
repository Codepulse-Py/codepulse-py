import { useEffect, useRef } from "react";
import { monaco } from "./monaco.ts";
import { type Recorder, storable } from "./recorder.ts";

const dark = window.matchMedia("(prefers-color-scheme: dark)");
const setTheme = () => monaco.editor.setTheme(dark.matches ? "vs-dark" : "vs");

export function CodeEditor({ recorder, onRun }: { recorder: Recorder; onRun: () => void }) {
  const host = useRef<HTMLDivElement>(null);
  const run = useRef(onRun);
  useEffect(() => {
    run.current = onRun;
  });

  useEffect(() => {
    const element = host.current!;
    const model = monaco.editor.createModel(recorder.text, "python");
    // On every system: otherwise Windows adds a character per line that offsets would count.
    model.setEOL(monaco.editor.EndOfLineSequence.LF);
    const editor = monaco.editor.create(element, {
      model,
      automaticLayout: true,
      fontSize: 14,
      minimap: { enabled: false },
      scrollBeyondLastLine: false,
      tabSize: 4,
      insertSpaces: true,
      detectIndentation: false,
      autoClosingBrackets: "never",
      autoClosingQuotes: "never",
      autoSurround: "never",
      ariaLabel: "Python code editor",
    });
    setTheme();
    dark.addEventListener("change", setTheme);

    // The browser's paste event comes just before the change it makes.
    let pasting = false;
    const onPaste = () => {
      pasting = true;
      setTimeout(() => (pasting = false));
    };
    element.addEventListener("paste", onPaste, true);

    editor.onKeyDown((e) => recorder.key(e.browserEvent.key));
    model.onDidChangeContent((e) => {
      recorder.edits(e.changes, pasting);
      pasting = false;
      // The two must never differ; if they do, record the real text and carry on.
      const text = storable(model.getValue());
      if (text !== recorder.text) {
        console.error("the recording differed from the editor and was corrected");
        recorder.edits([{ rangeOffset: 0, rangeLength: recorder.text.length, text }]);
      }
    });
    editor.onDidChangeCursorPosition((e) => {
      // Moved by the student, not by typing: the edits already tell where typing happens.
      if (e.reason === monaco.editor.CursorChangeReason.Explicit)
        recorder.cursor(model.getOffsetAt(e.position));
    });
    editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.Enter, () => run.current());
    editor.focus();

    return () => {
      dark.removeEventListener("change", setTheme);
      element.removeEventListener("paste", onPaste, true);
      editor.dispose();
      model.dispose();
    };
  }, [recorder]);

  return <div className="editor" ref={host} />;
}
