import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { CreateWebhookDialog } from "@/features/webhooks/CreateWebhookDialog";
import { http } from "@/lib/http";
import { apiError, renderScoped } from "@/test/render";

vi.mock("@/lib/http", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/http")>();
  return { ...original, http: { get: vi.fn(), post: vi.fn() } };
});

const post = vi.mocked(http.post);
const SECRET = "whsec_c3ludGhldGljLXNlY3JldC1mb3ItdGVzdHMtb25seSE=";
const URL = "http://mca-login:8000/otp-inbox";

function Harness() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button onClick={() => setOpen(true)}>open</Button>
      <CreateWebhookDialog open={open} onOpenChange={setOpen} />
    </>
  );
}

async function fillAndSubmit() {
  await userEvent.click(screen.getByRole("button", { name: "open" }));
  await userEvent.type(screen.getByLabelText("Name"), " mca-login ");
  await userEvent.type(screen.getByLabelText("URL"), URL);
  await userEvent.click(screen.getByRole("button", { name: "Create endpoint" }));
}

describe("CreateWebhookDialog", () => {
  beforeEach(() => {
    post.mockReset();
  });

  it("shows the secret once; reopening starts a fresh form without it", async () => {
    post.mockResolvedValueOnce({ data: { id: "w1", name: "mca-login", url: URL, enabled: true, secret: SECRET } });
    renderScoped(<Harness />);
    await fillAndSubmit();
    expect(await screen.findByTestId("webhook-secret")).toHaveTextContent(SECRET);
    expect(post).toHaveBeenCalledWith("/subdomains/pia/webhooks", { name: "mca-login", url: URL });
    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    await waitFor(() => expect(screen.queryByTestId("webhook-secret")).not.toBeInTheDocument());
    await userEvent.click(screen.getByRole("button", { name: "open" }));
    expect(await screen.findByRole("button", { name: "Create endpoint" })).toBeDisabled();
    expect(screen.getByLabelText("Name")).toHaveValue("");
    expect(screen.queryByText(SECRET)).not.toBeInTheDocument();
  });

  it("shows the server's reason when the host is not allowed", async () => {
    post.mockRejectedValueOnce(apiError(422, "The URL must be http(s) and point at a host the operator has allowed"));
    renderScoped(<Harness />);
    await fillAndSubmit();
    expect(await screen.findByRole("alert")).toHaveTextContent(/host the operator has allowed/);
    expect(screen.queryByTestId("webhook-secret")).not.toBeInTheDocument();
  });
});
