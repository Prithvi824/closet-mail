import { useState, type FormEvent } from "react";
import { toast } from "sonner";

import { FormError } from "@/components/FormError";
import { TextField } from "@/components/TextField";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { FieldGroup } from "@/components/ui/field";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { useUpdateWebhook } from "@/features/webhooks/api";
import type { Webhook } from "@/lib/api";
import { errorMessage } from "@/lib/http";

interface EditWebhookFormProps {
  endpoint: Webhook;
  onClose: () => void;
}

/** Name, URL and on/off of one endpoint (remounted per endpoint so drafts reset). */
function EditWebhookForm({ endpoint, onClose }: EditWebhookFormProps) {
  const [name, setName] = useState(endpoint.name);
  const [url, setUrl] = useState(endpoint.url);
  const [enabled, setEnabled] = useState(endpoint.enabled);
  const update = useUpdateWebhook();

  async function submit(event: FormEvent) {
    event.preventDefault();
    const saved = await update
      .mutateAsync({ id: endpoint.id, name: name.trim(), url: url.trim(), enabled })
      .catch(() => null);
    if (!saved) return;
    toast.success("Endpoint saved");
    onClose();
  }

  return (
    <form onSubmit={submit} noValidate>
      <DialogHeader>
        <DialogTitle>Edit webhook endpoint</DialogTitle>
        <DialogDescription>The signing secret stays the same.</DialogDescription>
      </DialogHeader>
      <FieldGroup className="py-4">
        <FormError message={update.error ? errorMessage(update.error, "Could not save the endpoint") : null} />
        <TextField
          id="edit-webhook-name"
          label="Name"
          value={name}
          maxLength={64}
          onChange={(event) => setName(event.target.value)}
        />
        <TextField
          id="edit-webhook-url"
          label="URL"
          type="url"
          value={url}
          maxLength={2048}
          autoComplete="off"
          onChange={(event) => setUrl(event.target.value)}
        />
        <div className="flex items-center justify-between gap-4">
          <div>
            <Label htmlFor="edit-webhook-enabled">Enabled</Label>
            <p className="text-xs text-muted-foreground">When off, its aliases forward mail normally.</p>
          </div>
          <Switch id="edit-webhook-enabled" checked={enabled} onCheckedChange={setEnabled} />
        </div>
      </FieldGroup>
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" disabled={!name.trim() || !url.trim() || update.isPending}>
          Save
        </Button>
      </DialogFooter>
    </form>
  );
}

interface EditWebhookDialogProps {
  /** Endpoint being edited; null keeps the dialog closed. */
  endpoint: Webhook | null;
  onClose: () => void;
}

/** Dialog for renaming an endpoint, pointing it elsewhere, or switching it on or off. */
export function EditWebhookDialog({ endpoint, onClose }: EditWebhookDialogProps) {
  return (
    <Dialog open={endpoint !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-lg">
        {endpoint ? <EditWebhookForm key={endpoint.id} endpoint={endpoint} onClose={onClose} /> : null}
      </DialogContent>
    </Dialog>
  );
}
