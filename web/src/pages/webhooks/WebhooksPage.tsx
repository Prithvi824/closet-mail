import { PlusIcon, WebhookIcon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/ConfirmDialog";
import { EmptyState } from "@/components/EmptyState";
import { PageHeader } from "@/components/PageHeader";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useDeleteWebhook, useWebhooks, webhookHost } from "@/features/webhooks/api";
import { CreateWebhookDialog } from "@/features/webhooks/CreateWebhookDialog";
import { EditWebhookDialog } from "@/features/webhooks/EditWebhookDialog";
import type { Webhook } from "@/lib/api";
import { formatDateTime, formatRelative } from "@/lib/format";
import { errorMessage } from "@/lib/http";

export function WebhooksPage() {
  const [createOpen, setCreateOpen] = useState(false);
  const [editing, setEditing] = useState<Webhook | null>(null);
  const [deleting, setDeleting] = useState<Webhook | null>(null);
  const webhooks = useWebhooks();
  const remove = useDeleteWebhook();

  async function confirmDelete() {
    if (!deleting) return;
    await remove.mutateAsync(deleting.id).then(
      () => toast.success("Endpoint deleted"),
      (error: unknown) => toast.error(errorMessage(error)),
    );
    setDeleting(null);
  }

  return (
    <>
      <PageHeader
        title="Webhooks"
        description="Deliver an alias's mail to an HTTP endpoint instead of forwarding it. Mail the endpoint declines is forwarded as usual."
        actions={
          <Button onClick={() => setCreateOpen(true)}>
            <PlusIcon /> New endpoint
          </Button>
        }
      />
      {webhooks.isPending ? <Skeleton className="h-24 w-full" /> : null}
      {webhooks.isError ? (
        <p className="text-sm text-destructive">{errorMessage(webhooks.error, "Could not load webhook endpoints")}</p>
      ) : null}
      {webhooks.data && webhooks.data.length === 0 ? (
        <EmptyState icon={WebhookIcon} title="No webhook endpoints yet">
          Create one, then choose it on an alias under "Deliver to webhook instead of forwarding".
        </EmptyState>
      ) : null}
      {webhooks.data && webhooks.data.length > 0 ? (
        <div className="overflow-hidden rounded-lg border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Endpoint</TableHead>
                <TableHead className="w-px">State</TableHead>
                <TableHead className="hidden w-px md:table-cell">Last status</TableHead>
                <TableHead className="hidden w-px lg:table-cell">Last delivery</TableHead>
                <TableHead className="w-px">
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {webhooks.data.map((endpoint) => (
                <TableRow key={endpoint.id}>
                  <TableCell className="max-w-0">
                    <p className="truncate font-medium">{endpoint.name}</p>
                    <p className="truncate font-mono text-xs text-muted-foreground" title={endpoint.url}>
                      {webhookHost(endpoint.url)}
                    </p>
                  </TableCell>
                  <TableCell>
                    <Badge variant={endpoint.enabled ? "default" : "outline"}>
                      {endpoint.enabled ? "Enabled" : "Off"}
                    </Badge>
                  </TableCell>
                  <TableCell className="hidden whitespace-nowrap tabular-nums text-muted-foreground md:table-cell">
                    {endpoint.last_status ?? "—"}
                  </TableCell>
                  <TableCell
                    className="hidden whitespace-nowrap text-muted-foreground lg:table-cell"
                    title={formatDateTime(endpoint.last_delivery_at)}
                  >
                    {formatRelative(endpoint.last_delivery_at)}
                  </TableCell>
                  <TableCell>
                    <div className="flex gap-1">
                      <Button size="sm" variant="ghost" onClick={() => setEditing(endpoint)}>
                        Edit
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => setDeleting(endpoint)}>
                        Delete
                      </Button>
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      ) : null}
      <CreateWebhookDialog open={createOpen} onOpenChange={setCreateOpen} />
      <EditWebhookDialog endpoint={editing} onClose={() => setEditing(null)} />
      <ConfirmDialog
        open={deleting !== null}
        onOpenChange={(open) => !open && setDeleting(null)}
        title={`Delete "${deleting?.name ?? ""}"?`}
        description="Aliases that deliver to it go back to forwarding their mail."
        confirmLabel="Delete"
        destructive
        pending={remove.isPending}
        onConfirm={() => void confirmDelete()}
      />
    </>
  );
}
