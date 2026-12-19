import { useState, type FormEvent } from "react";

import { CopyButton } from "@/components/CopyButton";
import { FormError } from "@/components/FormError";
import { TextField } from "@/components/TextField";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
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
import { useCreateWebhook } from "@/features/webhooks/api";
import { errorMessage } from "@/lib/http";

interface CreateWebhookDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

/** Create an endpoint; its signing secret is shown in this dialog once and is gone when it closes. */
export function CreateWebhookDialog({ open, onOpenChange }: CreateWebhookDialogProps) {
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [secret, setSecret] = useState<string | null>(null);
  const create = useCreateWebhook();

  function changeOpen(next: boolean) {
    if (!next) {
      setName("");
      setUrl("");
      setSecret(null);
      create.reset();
    }
    onOpenChange(next);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const created = await create.mutateAsync({ name: name.trim(), url: url.trim() }).catch(() => null);
    if (created) setSecret(created.secret);
  }

  return (
    <Dialog open={open} onOpenChange={changeOpen}>
      <DialogContent className="sm:max-w-lg">
        {secret ? (
          <>
            <DialogHeader>
              <DialogTitle>Copy the signing secret</DialogTitle>
              <DialogDescription>This is the only time it is shown.</DialogDescription>
            </DialogHeader>
            <Alert>
              <AlertTitle>Signing secret</AlertTitle>
              <AlertDescription className="flex items-center gap-1">
                <code data-testid="webhook-secret" className="font-mono text-xs break-all">
                  {secret}
                </code>
                <CopyButton value={secret} label="Copy secret" />
              </AlertDescription>
            </Alert>
            <p className="text-sm text-muted-foreground">
              Give it to the receiver so it can verify the <code className="font-mono">webhook-signature</code>{" "}
              header of each delivery.
            </p>
            <DialogFooter>
              <Button onClick={() => changeOpen(false)}>Done</Button>
            </DialogFooter>
          </>
        ) : (
          <form onSubmit={submit} noValidate>
            <DialogHeader>
              <DialogTitle>New webhook endpoint</DialogTitle>
              <DialogDescription>
                Mail for aliases that use it is POSTed there, signed. Only hosts the operator has allowed are accepted.
              </DialogDescription>
            </DialogHeader>
            <FieldGroup className="py-4">
              <FormError message={create.error ? errorMessage(create.error, "Could not create the endpoint") : null} />
              <TextField
                id="webhook-name"
                label="Name"
                value={name}
                maxLength={64}
                placeholder="e.g. mca-login"
                onChange={(event) => setName(event.target.value)}
              />
              <TextField
                id="webhook-url"
                label="URL"
                type="url"
                value={url}
                maxLength={2048}
                placeholder="http://mca-login:8000/otp-inbox"
                autoComplete="off"
                onChange={(event) => setUrl(event.target.value)}
              />
            </FieldGroup>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => changeOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={!name.trim() || !url.trim() || create.isPending}>
                Create endpoint
              </Button>
            </DialogFooter>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
