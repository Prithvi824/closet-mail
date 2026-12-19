import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { Webhook } from "@/lib/api";
import { http } from "@/lib/http";
import { WebhooksPage } from "@/pages/webhooks/WebhooksPage";
import { renderScoped } from "@/test/render";

vi.mock("@/lib/http", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/http")>();
  return { ...original, http: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() } };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const get = vi.mocked(http.get);
const patch = vi.mocked(http.patch);
const remove = vi.mocked(http.delete);

const endpoint: Webhook = {
  id: "w1",
  name: "mca-login",
  url: "http://mca-login:8000/otp-inbox",
  enabled: true,
  last_status: 200,
  last_delivery_at: "2026-12-18T08:28:19Z",
  created_at: "2026-12-01T10:00:00Z",
};
const idle: Webhook = {
  ...endpoint,
  id: "w2",
  name: "staging",
  url: "https://hooks.test/in",
  enabled: false,
  last_status: null,
  last_delivery_at: null,
};

describe("WebhooksPage", () => {
  beforeEach(() => {
    get.mockReset().mockResolvedValue({ data: [endpoint, idle] });
    patch.mockReset();
    remove.mockReset();
  });

  it("lists endpoints with host, state and last status", async () => {
    renderScoped(<WebhooksPage />, "acme", "webhooks");
    const row = (await screen.findByText("mca-login")).closest("tr")!;
    expect(get).toHaveBeenCalledWith("/subdomains/acme/webhooks");
    expect(within(row).getByText("mca-login:8000")).toBeInTheDocument();
    expect(within(row).getByText("Enabled")).toBeInTheDocument();
    expect(within(row).getByText("200")).toBeInTheDocument();
    const idleRow = screen.getByText("staging").closest("tr")!;
    expect(within(idleRow).getByText("hooks.test")).toBeInTheDocument();
    expect(within(idleRow).getByText("Off")).toBeInTheDocument();
    expect(within(idleRow).getByText("never")).toBeInTheDocument();
  });

  it("shows an empty state", async () => {
    get.mockResolvedValue({ data: [] });
    renderScoped(<WebhooksPage />, "acme", "webhooks");
    expect(await screen.findByText("No webhook endpoints yet")).toBeInTheDocument();
  });

  it("deletes only after confirmation", async () => {
    remove.mockResolvedValueOnce({ data: null });
    renderScoped(<WebhooksPage />, "acme", "webhooks");
    const row = (await screen.findByText("mca-login")).closest("tr")!;
    await userEvent.click(within(row).getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText('Delete "mca-login"?')).toBeInTheDocument();
    expect(remove).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(remove).toHaveBeenCalledWith("/subdomains/acme/webhooks/w1"));
  });

  it("edits name, URL and the enabled switch", async () => {
    patch.mockResolvedValueOnce({ data: { ...endpoint, name: "renamed", enabled: false } });
    renderScoped(<WebhooksPage />, "acme", "webhooks");
    const row = (await screen.findByText("mca-login")).closest("tr")!;
    await userEvent.click(within(row).getByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog");
    const name = within(dialog).getByLabelText("Name");
    expect(name).toHaveValue("mca-login");
    expect(within(dialog).getByLabelText("URL")).toHaveValue(endpoint.url);
    await userEvent.clear(name);
    await userEvent.type(name, "renamed");
    await userEvent.click(within(dialog).getByRole("switch", { name: "Enabled" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(patch).toHaveBeenCalledWith("/subdomains/acme/webhooks/w1", {
        name: "renamed",
        url: endpoint.url,
        enabled: false,
      }),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });
});
