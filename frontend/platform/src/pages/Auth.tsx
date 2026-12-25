import { type ReactNode, useState } from "react";
import { good, supabase } from "../api.ts";
import { Brand, Form, go, text } from "../ui.tsx";

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main className="auth">
      <Brand />
      <h1>{title}</h1>
      {children}
    </main>
  );
}

const here = () => location.origin + location.pathname;

const Email = () => (
  <label>E-mail address<input name="email" type="email" required autoComplete="email" maxLength={200} /></label>
);
const Password = ({ label = "Password", fresh = false }) => (
  <label>
    {label}
    <input name="password" type="password" required minLength={fresh ? 8 : undefined} maxLength={72}
      autoComplete={fresh ? "new-password" : "current-password"} />
    {fresh && <small>At least 8 characters</small>}
  </label>
);

export function SignIn() {
  return (
    <Card title="Sign in">
      <Form submit="Sign in" action={async (d) =>
        good(await supabase.auth.signInWithPassword({ email: text(d, "email"), password: String(d.get("password")) }))
      }>
        <Email />
        <Password />
      </Form>
      <p><a href="#/forgot">Forgot your password?</a></p>
      <p>New here? <a href="#/signup">Create an account</a></p>
    </Card>
  );
}

export function SignUp() {
  const [sent, setSent] = useState("");
  if (sent)
    return (
      <Card title="Check your e-mail">
        <p>We sent a message to {sent}. Open the link in it to finish your account.</p>
      </Card>
    );
  return (
    <Card title="Create an account">
      <Form submit="Create account" action={async (d) => {
        const email = text(d, "email");
        const { session } = good(await supabase.auth.signUp({
          email,
          password: String(d.get("password")),
          options: {
            data: { full_name: text(d, "full_name"), wants_instructor: d.get("teaches") ? "true" : "false" },
            emailRedirectTo: here(),
          },
        }));
        if (!session) setSent(email);
      }}>
        <label>Your name<input name="full_name" required maxLength={100} autoComplete="name" /></label>
        <Email />
        <Password fresh />
        <label className="check">
          <input name="teaches" type="checkbox" />
          I teach and need an instructor account
        </label>
        <small className="muted">An administrator confirms instructor accounts. Until then yours works as a student account.</small>
      </Form>
      <p>Already have an account? <a href="#/signin">Sign in</a></p>
    </Card>
  );
}

export function ForgotPassword() {
  return (
    <Card title="Reset your password">
      <p>We send you a link with which you can choose a new one.</p>
      <Form submit="Send the link" done="If there is an account with this address, the message is on its way."
        action={async (d) => good(await supabase.auth.resetPasswordForEmail(text(d, "email"), { redirectTo: here() }))}>
        <Email />
      </Form>
      <p><a href="#/signin">Back to sign in</a></p>
    </Card>
  );
}

export function NewPassword() {
  return (
    <Card title="Choose a new password">
      <Form submit="Save password" action={async (d) => {
        good(await supabase.auth.updateUser({ password: String(d.get("password")) }));
        go("/");
      }}>
        <Password label="New password" fresh />
      </Form>
    </Card>
  );
}
