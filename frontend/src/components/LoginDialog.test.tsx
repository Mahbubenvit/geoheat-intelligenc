import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { mockFetch, renderWithProviders } from "../test/utils";
import LoginDialog from "./LoginDialog";

async function fillSignUp() {
  // jsdom has no showModal(), so open the dialog by hand to make its fields usable.
  document.querySelector("dialog")!.setAttribute("open", "");
  await userEvent.click(screen.getByRole("button", { name: "Create one" }));
  await userEvent.type(screen.getByLabelText("Name"), "Sam");
  await userEvent.type(screen.getByLabelText("E-mail"), "sam@example.org");
  await userEvent.type(screen.getByLabelText("Password"), "heat-island-2026");
  await userEvent.click(screen.getByRole("button", { name: "Sign up" }));
}

describe("LoginDialog sign-up", () => {
  beforeEach(() => sessionStorage.clear());

  it("registers, logs in and closes", async () => {
    const { calls } = mockFetch({
      "POST /api/auth/register": [201, { id: 1 }],
      "POST /api/auth/login": { access_token: "t", expires_in: 3600 },
      "GET /api/auth/me": { id: 1, name: "Sam", email: "sam@example.org", role: "viewer" },
    });
    const onClose = vi.fn();
    renderWithProviders(<LoginDialog onClose={onClose} />);
    await fillSignUp();
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    const posts = calls.filter((c) => c.method === "POST").map((c) => c.url);
    expect(posts).toEqual(["/api/auth/register", "/api/auth/login"]);
  });

  it("shows why sign-up was refused and stays open", async () => {
    mockFetch({ "POST /api/auth/register": [403, { error: { code: "registration_disabled", message: "Self-registration is disabled" } }] });
    const onClose = vi.fn();
    renderWithProviders(<LoginDialog onClose={onClose} />);
    await fillSignUp();
    expect(await screen.findByText("Self-registration is disabled")).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
  });
});
