import { Brand } from "../ui.tsx";

const LEVELS = [
  ["A question", "about the student's own line"],
  ["A diagram", "of what Python really does"],
  ["A worked example", "with its output"],
  ["Side by side", "the program with the problem and without it"],
  ["An explanation", "with what to do"],
];

export function Landing() {
  return (
    <div className="landing">
      <header className="top">
        <Brand />
        <span className="spacer" />
        <a href="#/signin">Sign in</a>
        <a className="button" href="#/signup">Create an account</a>
      </header>
      <main>
        <section className="hero">
          <div>
            <h1>An error message says what broke. Not what was misunderstood.</h1>
            <p>
              CodePulse-Py is a Python course platform. While students write, it looks for seven common
              misconceptions in the code and in how it is being changed, and helps one step at a time.
            </p>
            <p className="row">
              <a className="button primary" href="#/try">Try the editor</a>
              <a className="button" href="#/signup">Create an account</a>
            </p>
            <p className="small">The editor works without an account. Nothing you write there leaves your browser.</p>
          </div>
          <figure aria-label="Example: a program with a misconception, and the first hint">
            <pre>
              <span className="n">1</span>marks = [55, 61, 74, 80, 92]{"\n"}
              <span className="hit"><span className="n">2</span>middle = marks[len(marks) / 2]</span>{"\n"}
              <span className="n">3</span>print(middle)
            </pre>
            <figcaption>
              <strong>A question for you</strong>
              What type of number does <code>len(marks) / 2</code> give you, and can a list use it as a position?
            </figcaption>
          </figure>
        </section>

        <section className="ladder">
          <h2>Help grows only when it is needed</h2>
          <ol>
            {LEVELS.map(([name, what]) => (
              <li key={name}><strong>{name}</strong> <span>{what}</span></li>
            ))}
          </ol>
        </section>

        <section className="both">
          <div>
            <h2>For students</h2>
            <ul>
              <li>Write and run Python in the browser. Nothing to install.</li>
              <li>Get hints about your own code while you work on it.</li>
              <li>See which ideas you have mastered and which are still open.</li>
              <li>Decide yourself whether your work is recorded for research.</li>
            </ul>
          </div>
          <div>
            <h2>For instructors</h2>
            <ul>
              <li>Open a course, share its code, and publish assignments.</li>
              <li>See which misconceptions are common in each assignment.</li>
              <li>See who may need help, and which help they already had.</li>
              <li>Read what students hand in. Their drafts stay private.</li>
            </ul>
          </div>
        </section>
      </main>
      <footer>
        A final-year research project at the Sri Lanka Institute of Information Technology (SLIIT).
      </footer>
    </div>
  );
}
