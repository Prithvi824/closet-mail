import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { AliasDetailSheet } from "@/features/aliases/AliasDetailSheet";
import { CreateAliasDialog } from "@/features/aliases/CreateAliasDialog";
import type { Webhook } from "@/lib/api";
import { http } from "@/lib/http";
import { makeAlias, recipient, subdomainSettings } from "@/test/fixtures";
import { renderScoped } from "@/test/render";

vi.mock("@/lib/http", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/http")>();
  return { ...original, http: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() } };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const get = vi.mocked(http.get);
const post = vi.mocked(http.post);
const patch = vi.mocked(http.patch);

const endpoint: Webhook = {
  id: "w1",
  name: "mca-login",
  url: "http://mca-login:8000/otp-inbox",
  enabled: true,
  last_status: null,
  last_delivery_at: null,
  created_at: "2026-12-01T10:00:00Z",
};
const plain = makeAlias("otp");
const attached = makeAlias("otp", { webhook_endpoint_id: endpoint.id });
const FIELD = "Deliver to webhook instead of forwarding";
let webhooks: Webhook[] = [endpoint];
let alias = plain;

function routeGet(url: string) {
  const data: Record<string, unknown> = {
    "/subdomains/acme/settings": subdomainSettings,
    "/subdomains/acme/labels": [],
    "/subdomains/acme/recipients": [recipient],
    "/subdomains/acme/webhooks": webhooks,
    "/subdomains/acme/aliases/otp": alias,
    "/subdomains/acme/aliases/otp/contacts": [],
  };
  if (!(url in data)) return Promise.reject(new Error(`unexpected GET ${url}`));
  return Promise.resolve({ data: data[url] });
}

async function choose(container: HTMLElement, option: RegExp) {
  await userEvent.click(await within(container).findByRole("combobox", { name: FIELD }));
  await userEvent.click(await screen.findByRole("option", { name: option }));
}

describe("alias webhook delivery", () => {
  beforeEach(() => {
    webhooks = [endpoint];
    alias = plain;
    get.mockReset().mockImplementation((url: string) => routeGet(url) as never);
    post.mockReset();
    patch.mockReset();
  });

  it("creates an alias that delivers to the chosen endpoint", async () => {
    post.mockResolvedValueOnce({ data: attached });
    renderScoped(<CreateAliasDialog open onOpenChange={() => {}} onCreated={() => {}} />, "acme", "aliases");
    const dialog = await screen.findByRole("dialog");
    await choose(dialog, /mca-login \(mca-login:8000\)/);
    await userEvent.click(within(dialog).getByRole("button", { name: "Create alias" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/subdomains/acme/aliases", {
        format: "words",
        description: null,
        recipient_ids: [],
        webhook_endpoint_id: "w1",
      }),
    );
  });

  it("offers no webhook choice when the subdomain has no endpoints", async () => {
    webhooks = [];
    renderScoped(<CreateAliasDialog open onOpenChange={() => {}} onCreated={() => {}} />, "acme", "aliases");
    const dialog = await screen.findByRole("dialog");
    await waitFor(() => expect(get).toHaveBeenCalledWith("/subdomains/acme/webhooks"));
    expect(within(dialog).queryByText(FIELD)).not.toBeInTheDocument();
  });

  it("attaches an endpoint to an existing alias", async () => {
    patch.mockResolvedValueOnce({ data: attached });
    renderScoped(<AliasDetailSheet aliasId="otp" onClose={() => {}} />, "acme", "aliases");
    const sheet = await screen.findByRole("dialog");
    const save = await within(sheet).findByRole("button", { name: "Save webhook" });
    expect(save).toBeDisabled();
    await choose(sheet, /mca-login/);
    await userEvent.click(save);
    await waitFor(() =>
      expect(patch).toHaveBeenCalledWith("/subdomains/acme/aliases/otp", { webhook_endpoint_id: "w1" }),
    );
  });

  it("detaches the endpoint by sending an explicit null", async () => {
    alias = attached;
    patch.mockResolvedValueOnce({ data: plain });
    renderScoped(<AliasDetailSheet aliasId="otp" onClose={() => {}} />, "acme", "aliases");
    const sheet = await screen.findByRole("dialog");
    const trigger = await within(sheet).findByRole("combobox", { name: FIELD });
    expect(trigger).toHaveTextContent("mca-login");
    await choose(sheet, /No webhook/);
    await userEvent.click(within(sheet).getByRole("button", { name: "Save webhook" }));
    await waitFor(() =>
      expect(patch).toHaveBeenCalledWith("/subdomains/acme/aliases/otp", { webhook_endpoint_id: null }),
    );
  });
});
