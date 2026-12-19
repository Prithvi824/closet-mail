import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { webhookHost } from "@/features/webhooks/api";
import type { Webhook } from "@/lib/api";

/** Radix Select has no empty value, so "forward normally" needs its own. */
const NO_WEBHOOK = "none";

interface WebhookSelectProps {
  id: string;
  endpoints: Webhook[];
  /** Selected endpoint id; null forwards normally. */
  value: string | null;
  onChange: (endpointId: string | null) => void;
  disabled?: boolean;
}

/** Pick the webhook endpoint an alias delivers to, or none. */
export function WebhookSelect({ id, endpoints, value, onChange, disabled = false }: WebhookSelectProps) {
  const isKnown = value !== null && endpoints.some((endpoint) => endpoint.id === value);

  return (
    <Select
      value={isKnown ? (value ?? NO_WEBHOOK) : NO_WEBHOOK}
      disabled={disabled}
      onValueChange={(next) => onChange(next === NO_WEBHOOK ? null : next)}
    >
      <SelectTrigger id={id} className="w-full">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={NO_WEBHOOK}>No webhook (forward normally)</SelectItem>
        {endpoints.map((endpoint) => (
          <SelectItem key={endpoint.id} value={endpoint.id}>
            {endpoint.name} ({webhookHost(endpoint.url)}){endpoint.enabled ? "" : " (off)"}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
