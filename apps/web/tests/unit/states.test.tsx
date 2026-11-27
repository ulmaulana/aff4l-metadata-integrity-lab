import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Button } from "../../src/components/ui/Button";
import { EmptyState, ErrorState, LoadingState } from "../../src/components/ui/states";

describe("EmptyState", () => {
  it("says what belongs here and offers the action that fills it", () => {
    render(
      <EmptyState
        title="No runs yet."
        description="Run a mutation to see results here."
        action={<Button variant="primary">Run mutation</Button>}
      />,
    );
    expect(screen.getByText("No runs yet.")).toBeDefined();
    expect(screen.getByText("Run a mutation to see results here.")).toBeDefined();
    expect(screen.getByRole("button", { name: "Run mutation" })).toBeDefined();
  });
});

describe("LoadingState", () => {
  it("is a static status message", () => {
    render(<LoadingState label="Loading runs" />);
    const status = screen.getByRole("status");
    expect(status.textContent).toBe("Loading runs");
    expect(status.className).not.toMatch(/animate-/);
  });
});

describe("ErrorState", () => {
  it("names the failed step and exit code and offers Re-run", () => {
    const onRetry = vi.fn();
    render(
      <ErrorState
        step="Verify signature"
        exitCode={2}
        detail="openssl reported a bad signature."
        onRetry={onRetry}
      />,
    );
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain("Verify signature failed with exit code 2.");
    expect(alert.textContent).toContain("openssl reported a bad signature.");
    fireEvent.click(screen.getByRole("button", { name: "Re-run" }));
    expect(onRetry).toHaveBeenCalledOnce();
  });

  it("omits the exit code when there was no process", () => {
    render(<ErrorState step="Load runs" onRetry={vi.fn()} retryLabel="Load runs" />);
    expect(screen.getByRole("alert").textContent).toContain("Load runs failed.");
    expect(screen.getByRole("button", { name: "Load runs" })).toBeDefined();
  });
});
