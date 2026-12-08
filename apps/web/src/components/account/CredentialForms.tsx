import { useEffect, useState, type ReactNode, type SubmitEvent } from "react";
import { useNavigate } from "react-router";
import { useChangePassword, useRegister, useSignIn, type MeOut } from "../../api/account";
import {
  DISPLAY_NAME_RULE,
  PASSWORD_RULE,
  USERNAME_RULE,
  credentialError,
  displayNameProblem,
  newPasswordProblem,
  usernameProblem,
  type CredentialError,
  type CredentialField,
} from "../../lib/credentials";
import { Button } from "../ui/Button";
import { InputField } from "../ui/InputField";

type FieldErrors<TField extends string> = Partial<Record<TField | "form", string>>;

/** True when no field has an error. */
function isClean(errors: Record<string, string | undefined>): boolean {
  return Object.values(errors).every((value) => value === undefined);
}

/** Only the errors that are set, so `error` is never passed as undefined. */
function errorProp(message: string | undefined): { error?: string } {
  return message === undefined ? {} : { error: message };
}

/** The longest delay setTimeout holds; a longer one fires at once. */
const MAX_TIMER_DELAY = 2_147_483_647;

/**
 * A pause after a 429 (too many attempts): its message stays at the form and
 * the submit button stays disabled until Retry-After has passed; then both
 * clear on their own.
 */
function usePause() {
  const [pause, setPause] = useState<{ until: number; message: string } | null>(null);
  useEffect(() => {
    if (pause === null) return;
    const timer = window.setTimeout(
      () => {
        // A wait longer than one timer, or a timer that fired early: wait again.
        setPause(Date.now() < pause.until ? { ...pause } : null);
      },
      Math.min(MAX_TIMER_DELAY, Math.max(0, pause.until - Date.now())),
    );
    return () => {
      window.clearTimeout(timer);
    };
  }, [pause]);
  return {
    paused: pause !== null,
    message: pause?.message,
    /** Places an error: a paused one starts the pause, any other ends it. */
    place(placed: CredentialError): CredentialError | null {
      if (placed.pausedUntil === undefined) {
        setPause(null);
        return placed;
      }
      setPause({ until: placed.pausedUntil, message: placed.message });
      return null;
    },
  };
}

/**
 * Where to go after signing in: a suspended account can only read its account
 * page and sign out, so it goes there instead of `next`.
 */
function afterSignIn(me: MeOut, next: string): string {
  return me.user?.suspended === true ? "/account" : next;
}

/** A form-level error (wrong credentials, too many attempts, a refused request). */
function FormError({ message }: { message: string | undefined }) {
  if (message === undefined) return null;
  return (
    <p
      role="alert"
      className="border-l-2 border-l-primary bg-on-primary px-md py-sm type-body-md text-primary"
    >
      {message}
    </p>
  );
}

function FormFrame({
  label,
  onSubmit,
  children,
}: {
  label: string;
  onSubmit: (event: SubmitEvent<HTMLFormElement>) => void;
  children: ReactNode;
}) {
  return (
    <form
      noValidate
      aria-label={label}
      onSubmit={onSubmit}
      className="flex w-full max-w-120 flex-col gap-md"
    >
      {children}
    </form>
  );
}

const usernameInput = {
  autoComplete: "username",
  autoCapitalize: "none",
  autoCorrect: "off",
  spellCheck: false,
} as const;

export interface CredentialFormProps {
  /** A safe same-site path to go to afterwards (safeNextPath). */
  next: string;
}

/** Sign in with a username and a password (POST /api/auth/login). */
export function SignInForm({ next }: CredentialFormProps) {
  const navigate = useNavigate();
  const signIn = useSignIn();
  const pause = usePause();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<FieldErrors<"username" | "password">>({});

  const onSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const found: FieldErrors<"username" | "password"> = {};
    if (username.trim() === "") found.username = "Enter your username.";
    if (password === "") found.password = "Enter your password.";
    setErrors(found);
    if (!isClean(found)) return;
    signIn.mutate(
      { username: username.trim(), password },
      {
        onSuccess: (me) => {
          setPassword("");
          void navigate(afterSignIn(me, next), { replace: true });
        },
        onError: (error) => {
          const placed = pause.place(credentialError(error, "sign-in"));
          setErrors(placed === null ? {} : { [placed.field]: placed.message });
        },
        // The variables hold the passwords: drop them once the answer is read.
        onSettled: () => {
          signIn.reset();
        },
      },
    );
  };

  return (
    <FormFrame label="Sign in" onSubmit={onSubmit}>
      <InputField
        label="Username"
        name="username"
        value={username}
        {...usernameInput}
        {...errorProp(errors.username)}
        onChange={(event) => {
          setUsername(event.currentTarget.value);
        }}
      />
      <InputField
        label="Password"
        name="password"
        type="password"
        autoComplete="current-password"
        value={password}
        {...errorProp(errors.password)}
        onChange={(event) => {
          setPassword(event.currentTarget.value);
        }}
      />
      <FormError message={errors.form ?? pause.message} />
      <div>
        <Button type="submit" variant="primary" disabled={signIn.isPending || pause.paused}>
          Sign in
        </Button>
      </div>
      {signIn.isPending ? (
        <p role="status" className="type-body-sm text-secondary">
          Signing in.
        </p>
      ) : null}
    </FormFrame>
  );
}

type RegisterField = "username" | "password" | "confirmPassword" | "displayName";

/** Create an account and sign it in (POST /api/auth/register). */
export function RegisterForm({ next }: CredentialFormProps) {
  const navigate = useNavigate();
  const register = useRegister();
  const pause = usePause();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [errors, setErrors] = useState<FieldErrors<RegisterField>>({});

  const onSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const found: FieldErrors<RegisterField> = {};
    const usernameError = usernameProblem(username);
    if (usernameError !== null) found.username = usernameError;
    const passwordError = newPasswordProblem(password, username);
    if (passwordError !== null) found.password = passwordError;
    if (confirmPassword !== password) found.confirmPassword = "The two passwords do not match.";
    const displayNameError = displayNameProblem(displayName);
    if (displayNameError !== null) found.displayName = displayNameError;
    setErrors(found);
    if (!isClean(found)) return;
    const name = displayName.trim();
    register.mutate(
      {
        username: username.trim(),
        password,
        ...(name === "" ? {} : { display_name: name }),
      },
      {
        onSuccess: () => {
          setPassword("");
          setConfirmPassword("");
          void navigate(next, { replace: true });
        },
        onError: (error) => {
          const placed = pause.place(credentialError(error, "register"));
          setErrors(placed === null ? {} : { [placed.field]: placed.message });
        },
        // The variables hold the passwords: drop them once the answer is read.
        onSettled: () => {
          register.reset();
        },
      },
    );
  };

  return (
    <FormFrame label="Create account" onSubmit={onSubmit}>
      <InputField
        label="Username"
        name="username"
        hint={USERNAME_RULE}
        value={username}
        {...usernameInput}
        {...errorProp(errors.username)}
        onChange={(event) => {
          setUsername(event.currentTarget.value);
        }}
      />
      <InputField
        label="Password"
        name="new-password"
        type="password"
        autoComplete="new-password"
        hint={PASSWORD_RULE}
        value={password}
        {...errorProp(errors.password)}
        onChange={(event) => {
          setPassword(event.currentTarget.value);
        }}
      />
      <InputField
        label="Confirm password"
        name="confirm-password"
        type="password"
        autoComplete="new-password"
        value={confirmPassword}
        {...errorProp(errors.confirmPassword)}
        onChange={(event) => {
          setConfirmPassword(event.currentTarget.value);
        }}
      />
      <InputField
        label="Display name (optional)"
        name="display-name"
        autoComplete="nickname"
        hint={DISPLAY_NAME_RULE}
        value={displayName}
        {...errorProp(errors.displayName)}
        onChange={(event) => {
          setDisplayName(event.currentTarget.value);
        }}
      />
      <FormError message={errors.form ?? pause.message} />
      <div>
        <Button type="submit" variant="primary" disabled={register.isPending || pause.paused}>
          Create account
        </Button>
      </div>
      {register.isPending ? (
        <p role="status" className="type-body-sm text-secondary">
          Creating the account.
        </p>
      ) : null}
    </FormFrame>
  );
}

type ChangeField = Extract<CredentialField, "currentPassword" | "newPassword"> | "confirmPassword";

/** Change the password from the account page; every other session ends. */
export function ChangePasswordForm({ username }: { username: string }) {
  const change = useChangePassword();
  const pause = usePause();
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [errors, setErrors] = useState<FieldErrors<ChangeField>>({});
  const [done, setDone] = useState<string | null>(null);

  const onSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    setDone(null);
    const found: FieldErrors<ChangeField> = {};
    if (currentPassword === "") found.currentPassword = "Enter your current password.";
    const passwordError = newPasswordProblem(newPassword, username);
    if (passwordError !== null) found.newPassword = passwordError;
    if (confirmPassword !== newPassword) found.confirmPassword = "The two passwords do not match.";
    setErrors(found);
    if (!isClean(found)) return;
    change.mutate(
      { current_password: currentPassword, new_password: newPassword },
      {
        onSuccess: (out) => {
          setCurrentPassword("");
          setNewPassword("");
          setConfirmPassword("");
          const ended = out.other_sessions_ended;
          setDone(
            `Password changed. ${ended === 0 ? "No other session was open." : `${String(ended)} other ${ended === 1 ? "session" : "sessions"} ended.`}`,
          );
        },
        onError: (error) => {
          const placed = pause.place(credentialError(error, "change-password"));
          setErrors(placed === null ? {} : { [placed.field]: placed.message });
        },
        // The variables hold the passwords: drop them once the answer is read.
        onSettled: () => {
          change.reset();
        },
      },
    );
  };

  return (
    <FormFrame label="Change password" onSubmit={onSubmit}>
      <p className="type-body-md text-secondary">
        Changing the password signs out every other session of this account; this one stays signed
        in. {PASSWORD_RULE}
      </p>
      <InputField
        label="Current password"
        name="current-password"
        type="password"
        autoComplete="current-password"
        value={currentPassword}
        {...errorProp(errors.currentPassword)}
        onChange={(event) => {
          setCurrentPassword(event.currentTarget.value);
        }}
      />
      <InputField
        label="New password"
        name="new-password"
        type="password"
        autoComplete="new-password"
        value={newPassword}
        {...errorProp(errors.newPassword)}
        onChange={(event) => {
          setNewPassword(event.currentTarget.value);
        }}
      />
      <InputField
        label="Confirm new password"
        name="confirm-password"
        type="password"
        autoComplete="new-password"
        value={confirmPassword}
        {...errorProp(errors.confirmPassword)}
        onChange={(event) => {
          setConfirmPassword(event.currentTarget.value);
        }}
      />
      <FormError message={errors.form ?? pause.message} />
      <div>
        <Button type="submit" disabled={change.isPending || pause.paused}>
          Change password
        </Button>
      </div>
      <p role="status" className="type-body-sm text-primary">
        {change.isPending ? "Changing the password." : done}
      </p>
    </FormFrame>
  );
}
