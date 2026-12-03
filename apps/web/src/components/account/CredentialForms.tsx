import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode, type SubmitEvent } from "react";
import { useNavigate } from "react-router";
import * as api from "../../api/endpoints";
import { queryKeys } from "../../api/queries";
import {
  DISPLAY_NAME_RULE,
  PASSWORD_RULE,
  USERNAME_RULE,
  credentialError,
  displayNameProblem,
  newPasswordProblem,
  usernameProblem,
  type CredentialField,
} from "../../lib/credentials";
import { Button } from "../ui/Button";
import { InputField } from "../ui/InputField";

type FieldErrors<TField extends string> = Partial<Record<TField | "form", string>>;

function isClean(errors: Record<string, string | undefined>): boolean {
  return Object.values(errors).every((value) => value === undefined);
}

function errorProp(message: string | undefined): { error?: string } {
  return message === undefined ? {} : { error: message };
}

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
  /** A safe same-site path to go to afterwards. */
  next: string;
}

/** Sign in with a username and a password (POST /api/auth/login). */
export function SignInForm({ next }: CredentialFormProps) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<FieldErrors<"username" | "password">>({});

  const signIn = useMutation({
    mutationFn: api.signInLocal,
    onSuccess: (me) => {
      queryClient.setQueryData(queryKeys.me, me);
      void queryClient.invalidateQueries({ queryKey: queryKeys.account });
      void queryClient.invalidateQueries({ queryKey: ["containers"] });
      void queryClient.invalidateQueries({ queryKey: ["mutations"] });
      void queryClient.invalidateQueries({ queryKey: ["runs"] });
      void queryClient.invalidateQueries({ queryKey: queryKeys.runSets });
    },
  });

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
        onSuccess: () => {
          setPassword("");
          void navigate(next, { replace: true });
        },
        onError: (error) => {
          const placed = credentialError(error, "sign-in");
          setErrors({ [placed.field]: placed.message });
        },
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
      <FormError message={errors.form} />
      <div>
        <Button type="submit" variant="primary" disabled={signIn.isPending}>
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

/** Create a local account and sign it in (POST /api/auth/register). */
export function RegisterForm({ next }: CredentialFormProps) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [errors, setErrors] = useState<FieldErrors<RegisterField>>({});

  const register = useMutation({
    mutationFn: api.registerAccount,
    onSuccess: (me) => {
      queryClient.setQueryData(queryKeys.me, me);
      void queryClient.invalidateQueries({ queryKey: queryKeys.account });
      void queryClient.invalidateQueries({ queryKey: ["containers"] });
      void queryClient.invalidateQueries({ queryKey: ["mutations"] });
      void queryClient.invalidateQueries({ queryKey: ["runs"] });
      void queryClient.invalidateQueries({ queryKey: queryKeys.runSets });
    },
  });

  const onSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const found: FieldErrors<RegisterField> = {};
    const nameError = usernameProblem(username);
    if (nameError !== null) found.username = nameError;
    const passwordError = newPasswordProblem(password, username);
    if (passwordError !== null) found.password = passwordError;
    if (confirmPassword !== password) found.confirmPassword = "The two passwords do not match.";
    const displayError = displayNameProblem(displayName);
    if (displayError !== null) found.displayName = displayError;
    setErrors(found);
    if (!isClean(found)) return;
    const trimmedDisplay = displayName.trim();
    register.mutate(
      {
        username: username.trim(),
        password,
        ...(trimmedDisplay === "" ? {} : { display_name: trimmedDisplay }),
      },
      {
        onSuccess: () => {
          setPassword("");
          setConfirmPassword("");
          void navigate(next, { replace: true });
        },
        onError: (error) => {
          const placed = credentialError(error, "register");
          setErrors({ [placed.field]: placed.message });
        },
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
      <FormError message={errors.form} />
      <div>
        <Button type="submit" variant="primary" disabled={register.isPending}>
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
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [errors, setErrors] = useState<FieldErrors<ChangeField>>({});
  const [done, setDone] = useState<string | null>(null);

  const change = useMutation({
    mutationFn: api.changePassword,
  });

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
          const placed = credentialError(error, "change-password");
          setErrors({ [placed.field]: placed.message });
        },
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
      <FormError message={errors.form} />
      <div>
        <Button type="submit" disabled={change.isPending}>
          Change password
        </Button>
      </div>
      <p role="status" className="type-body-sm text-primary">
        {change.isPending ? "Changing the password." : done}
      </p>
    </FormFrame>
  );
}
