// Sign-in (web.md 5.1). The button is a plain link to /api/v1/auth/login?next=<next>: the
// browser leaves the application, signs in on the sign-in service's page and comes back.
// The page never sees a token.

import { Navigate, useSearchParams } from "react-router";
import { safeNext, signInUrl } from "../api/base";
import type { Me } from "../api/generated/model";
import { cellLabel } from "../components/Frame";

export const SIGN_IN_ERRORS: Readonly<Record<string, string>> = {
  sign_in_expired: "Signing in took too long. Start again.",
  sign_in_failed: "Sign-in did not succeed. Start again.",
  sign_in_not_configured: "This portal is not registered with the sign-in service. Tell the administrator.",
  identity_unavailable: "The sign-in service cannot be reached. Try again in a moment.",
};

export function SignIn({ me }: { me: Me }) {
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  const error = params.get("error");

  if (me.signed_in) return <Navigate to={next} replace />;

  const sentence = error ? (Object.hasOwn(SIGN_IN_ERRORS, error) ? SIGN_IN_ERRORS[error] : null) : null;
  return (
    <section className="signin">
      <h1>Sign in</h1>
      <p>You are about to sign in to the {cellLabel(me.region)}.</p>
      {sentence && (
        <p className="refusal" role="alert">
          {sentence}
        </p>
      )}
      <a className="button" href={signInUrl(next)}>
        Sign in
      </a>
    </section>
  );
}
