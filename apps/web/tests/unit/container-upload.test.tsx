import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { CONTAINER_UPLOAD_LIMIT, UploadFailure, type uploadContainer } from "../../src/api/uploads";
import { ContainerUploadForm } from "../../src/components/containers/ContainerUploadForm";

type Upload = typeof uploadContainer;
type UploadOptions = Parameters<Upload>[1];

function fileOfSize(size: number): File {
  const file = new File([new Uint8Array(16)], "upload-test.aff4");
  Object.defineProperty(file, "size", { value: size });
  return file;
}

function renderForm(upload: Upload) {
  render(
    <MemoryRouter>
      <ContainerUploadForm upload={upload} />
    </MemoryRouter>,
  );
  return {
    input: screen.getByLabelText("Container file"),
    submit: screen.getByRole("button", { name: "Add container" }),
  };
}

function choose(input: HTMLElement, file: File) {
  fireEvent.change(input, { target: { files: [file] } });
}

describe("ContainerUploadForm", () => {
  it("states the 25 MB limit and refuses a larger file in the browser", () => {
    const upload = vi.fn<Upload>();
    const { input, submit } = renderForm(upload);
    expect(screen.getByText(/at most 25\.0 MB/)).toBeDefined();

    choose(input, fileOfSize(CONTAINER_UPLOAD_LIMIT + 1));
    expect(screen.getByText("The file is 25.1 MB; the limit is 25.0 MB.")).toBeDefined();
    expect(input.getAttribute("aria-invalid")).toBe("true");
    fireEvent.click(submit);
    expect(upload).not.toHaveBeenCalled();
  });

  it("asks for a file when none is chosen", () => {
    const upload = vi.fn<Upload>();
    const { submit } = renderForm(upload);
    fireEvent.click(submit);
    expect(screen.getByText("Choose a container file.")).toBeDefined();
    expect(upload).not.toHaveBeenCalled();
  });

  it("shows each step, the progress, and the recorded container", async () => {
    let options: UploadOptions | undefined;
    let finish: (value: Awaited<ReturnType<Upload>>) => void = () => undefined;
    const upload = vi.fn<Upload>((_file, given) => {
      options = given;
      return new Promise((resolve) => {
        finish = resolve;
      });
    });
    const { input, submit } = renderForm(upload);
    choose(input, fileOfSize(4 * 1024 * 1024));
    fireEvent.click(submit);

    expect(screen.getByRole("status").textContent).toContain("Preparing the upload");
    expect(submit.hasAttribute("disabled")).toBe(true);

    act(() => {
      options?.onStep?.("send");
      options?.onProgress?.({ sent: 1024 * 1024, total: 4 * 1024 * 1024 });
    });
    const progress = screen.getByRole("progressbar", { name: "Upload progress" });
    expect(progress.getAttribute("value")).toBe(String(1024 * 1024));
    expect(progress.getAttribute("max")).toBe(String(4 * 1024 * 1024));
    expect(screen.getByText("1.0 MB of 4.0 MB sent (25%)")).toBeDefined();

    act(() => {
      options?.onStep?.("check");
    });
    expect(screen.getByRole("status").textContent).toContain("Checking the container");

    await act(async () => {
      finish({ id: 7, displayName: "upload-test.aff4", digest: "ab".repeat(32), size: 4096 });
      await Promise.resolve();
    });
    const link = screen.getByRole("link", { name: "upload-test.aff4" });
    expect(link.getAttribute("href")).toBe("/containers/7");
    expect(screen.getByRole("status").textContent).toContain("abab abab");
  });

  it("shows the step that failed and the api's reason, and re-runs the upload", async () => {
    const upload = vi
      .fn<Upload>()
      .mockRejectedValueOnce(
        new UploadFailure(
          "check",
          "Reading the container failed: the container has more than 2,000 members.",
        ),
      )
      .mockResolvedValueOnce({
        id: 8,
        displayName: "second.aff4",
        digest: "cd".repeat(32),
        size: 1,
      });
    const { input, submit } = renderForm(upload);
    choose(input, fileOfSize(2048));
    await act(async () => {
      fireEvent.click(submit);
      await Promise.resolve();
    });

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Checking the container failed.");
    expect(alert.textContent).toContain(
      "Reading the container failed: the container has more than 2,000 members.",
    );
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Re-run upload" }));
      await Promise.resolve();
    });
    expect(upload).toHaveBeenCalledTimes(2);
    expect(await screen.findByRole("link", { name: "second.aff4" })).toBeDefined();
  });
});
