import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { cn } from "../../lib/cn";
import { Button } from "../ui/Button";

/** Closing time of an expanded panel (DESIGN.md "Motion"); the panel is removed after it. */
const COLLAPSE_MS = 160;

type Phase = "closed" | "open" | "closing";

export interface ConfirmActionProps {
  /**
   * A verb and its object, for example "Delete my account". The trigger and the
   * confirming button carry the same label (DESIGN.md "Button and action labels").
   */
  label: string;
  /** The question the confirmation asks, for example "Delete your account and all its data?" */
  question: string;
  /** What happens, in plain words. */
  description: ReactNode;
  cancelLabel?: string;
  /** The confirming button; primary only where the screen has no other primary button. */
  confirmVariant?: "primary" | "secondary";
  /** Added to the buttons' accessible names when several appear, for example "of Ada". */
  context?: string;
  pending?: boolean;
  /** Shown while the action runs, for example "Scheduling the deletion." */
  pendingText?: string;
  /** Why the action failed, in one sentence. */
  error?: string | null;
  disabled?: boolean;
  onConfirm: () => void;
  className?: string;
}

/**
 * A destructive action with a confirmation step that pushes the content below
 * it down (DESIGN.md "Elevation & Depth": no overlays). The trigger gives way
 * to the confirmation; cancelling returns focus to the trigger.
 */
export function ConfirmAction({
  label,
  question,
  description,
  cancelLabel = "Cancel",
  confirmVariant = "secondary",
  context,
  pending = false,
  pendingText,
  error = null,
  disabled = false,
  onConfirm,
  className,
}: ConfirmActionProps) {
  const questionId = useId();
  const [phase, setPhase] = useState<Phase>("closed");
  const triggerRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const returnFocus = useRef(false);
  const timer = useRef<number | undefined>(undefined);

  useEffect(
    () => () => {
      window.clearTimeout(timer.current);
    },
    [],
  );

  useEffect(() => {
    if (phase === "open") panelRef.current?.focus();
    if (phase === "closed" && returnFocus.current) {
      returnFocus.current = false;
      triggerRef.current?.focus();
    }
  }, [phase]);

  const cancel = () => {
    setPhase("closing");
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      returnFocus.current = true;
      setPhase("closed");
    }, COLLAPSE_MS);
  };

  // The accessible name starts with the visible label (WCAG 2.5.3 Label in Name).
  const named = (text: string) => (context === undefined ? undefined : `${text} ${context}`);

  if (phase === "closed") {
    return (
      <div className={className}>
        <Button
          ref={triggerRef}
          variant="secondary"
          disabled={disabled}
          aria-label={named(label)}
          onClick={() => {
            setPhase("open");
          }}
        >
          {label}
        </Button>
      </div>
    );
  }

  const isOpen = phase === "open";
  return (
    <div
      inert={!isOpen}
      data-state={phase}
      className={cn(
        "grid transition-[grid-template-rows]",
        isOpen
          ? "grid-rows-[1fr] duration-240 ease-expand starting:grid-rows-[0fr]"
          : "grid-rows-[0fr] duration-160 ease-collapse",
        className,
      )}
    >
      <div className="min-h-0 overflow-hidden">
        <div
          ref={panelRef}
          tabIndex={-1}
          role="group"
          aria-labelledby={questionId}
          className="flex flex-col items-start gap-md border-l-2 border-l-primary bg-on-primary px-md py-md"
        >
          <p id={questionId} className="type-label-md text-primary">
            {question}
          </p>
          <div className="max-w-[72ch] type-body-md text-secondary">{description}</div>
          {error === null ? null : (
            <p role="alert" className="type-body-md text-primary">
              {error}
            </p>
          )}
          {pending && pendingText !== undefined ? (
            <p role="status" className="type-body-sm text-secondary">
              {pendingText}
            </p>
          ) : null}
          <div className="flex flex-wrap gap-sm">
            <Button
              variant={confirmVariant}
              aria-label={named(label)}
              disabled={pending}
              onClick={onConfirm}
            >
              {label}
            </Button>
            <Button
              variant="secondary"
              aria-label={named(cancelLabel)}
              disabled={pending}
              onClick={cancel}
            >
              {cancelLabel}
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
