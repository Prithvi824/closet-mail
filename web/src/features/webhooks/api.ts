import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { aliasKeys } from "@/features/aliases/api";
import { useSubdomainLabel } from "@/features/subdomains/useSubdomainLabel";
import type { Webhook, WebhookCreate, WebhookCreated, WebhookUpdate } from "@/lib/api";
import { http } from "@/lib/http";
import { sub } from "@/lib/paths";

export const webhooksKey = (label: string) => ["s", label, "webhooks"] as const;

/** Host (with port) of an endpoint URL for display; the raw value when it does not parse. */
export function webhookHost(url: string): string {
  try {
    return new URL(url).host;
  } catch {
    return url;
  }
}

export function useWebhooks() {
  const label = useSubdomainLabel();
  return useQuery({
    queryKey: webhooksKey(label),
    queryFn: async () => (await http.get<Webhook[]>(sub(label, "/webhooks"))).data,
  });
}

/** The response carries the signing secret; it cannot be fetched again. */
export function useCreateWebhook() {
  const label = useSubdomainLabel();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (input: WebhookCreate) =>
      (await http.post<WebhookCreated>(sub(label, "/webhooks"), input)).data,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: webhooksKey(label) }),
  });
}

export function useUpdateWebhook() {
  const label = useSubdomainLabel();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, ...changes }: WebhookUpdate & { id: string }) =>
      (await http.patch<Webhook>(sub(label, `/webhooks/${id}`), changes)).data,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: webhooksKey(label) }),
  });
}

/** Deleting an endpoint detaches it from its aliases, so cached aliases are refreshed too. */
export function useDeleteWebhook() {
  const label = useSubdomainLabel();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (id: string) => {
      await http.delete(sub(label, `/webhooks/${id}`));
    },
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: webhooksKey(label) }),
        queryClient.invalidateQueries({ queryKey: aliasKeys.all(label) }),
        queryClient.invalidateQueries({ queryKey: aliasKeys.details(label) }),
      ]),
  });
}
