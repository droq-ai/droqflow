import { useState } from "react";
import { DialogClose } from "@radix-ui/react-dialog";
import { AlertTriangle, Trash2 } from "lucide-react";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "../../components/ui/dialog";

export default function CleanWorkflowConfirmationModal({
  children,
  onConfirm,
  workflowName,
  open,
  setOpen,
}: {
  children?: JSX.Element;
  onConfirm: (e: React.MouseEvent<HTMLButtonElement, MouseEvent>) => void;
  workflowName?: string;
  open?: boolean;
  setOpen?: (open: boolean) => void;
}) {
  const [confirmationText, setConfirmationText] = useState("");

  // Check if confirmation text matches the workflow name
  const isConfirmed = workflowName && confirmationText === workflowName;

  // Reset confirmation text when modal opens/closes
  const handleOpenChange = (open: boolean) => {
    if (!open) {
      setConfirmationText("");
    }
    setOpen?.(open);
  };

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="sm:max-w-[500px]">
        <DialogHeader>
          <DialogTitle>
            <div className="flex items-center gap-2">
              <span>Remove Deployment</span>
            </div>
          </DialogTitle>
          <DialogDescription className="pt-2">
            Are you sure you want to completely remove the deployment for{" "}
            <span className="font-semibold text-foreground">
              "{workflowName || "this workflow"}"
            </span>
            ?
          </DialogDescription>
        </DialogHeader>
        <div className="py-4 space-y-3">
          <div className="bg-destructive/10 border border-destructive/20 rounded-lg p-4 space-y-2">
            <div className="flex items-start gap-2">
              <AlertTriangle className="h-4 w-4 text-destructive mt-0.5 flex-shrink-0" />
              <div className="text-sm text-foreground space-y-1">
                <p className="font-semibold">This action will permanently remove:</p>
                <ul className="list-disc list-inside space-y-1 text-muted-foreground ml-2">
                  <li>Kubernetes namespace and all resources</li>
                  <li>All deployment artifacts and generated files</li>
                  <li>All deployment logs</li>
                  <li>Deployment record from database</li>
                </ul>
              </div>
            </div>
          </div>
          <div className="bg-yellow-500/10 border border-yellow-500/20 rounded-lg p-3">
            <div className="flex items-start gap-2">
              <AlertTriangle className="h-4 w-4 text-yellow-600 dark:text-yellow-500 mt-0.5 flex-shrink-0" />
              <p className="text-sm text-yellow-800 dark:text-yellow-200">
                <span className="font-semibold">Warning:</span> This action
                cannot be undone. You will need to redeploy the workflow to use
                it again.
              </p>
            </div>
          </div>
          <div className="space-y-2">
            <label htmlFor="confirmation-input" className="text-sm font-medium">
              Type <span className="font-mono bg-muted px-1 rounded">{workflowName || "workflow name"}</span> to confirm:
            </label>
            <Input
              id="confirmation-input"
              type="text"
              value={confirmationText}
              onChange={(e) => setConfirmationText(e.target.value)}
              placeholder={workflowName || "workflow name"}
              className="w-full"
              data-testid="workflow-confirmation-input"
            />
          </div>
        </div>
        <DialogFooter>
          <DialogClose asChild>
            <Button
              onClick={(e) => e.stopPropagation()}
              className="mr-1"
              variant="outline"
              data-testid="btn_cancel_clean_workflow_modal"
            >
              Cancel
            </Button>
          </DialogClose>
          <Button
              type="submit"
              variant="destructive"
              onClick={(e) => {
                e.preventDefault();
                e.stopPropagation();
                onConfirm(e);
              }}
              data-testid="btn_confirm_clean_workflow_modal"
              className="gap-2"
              disabled={!isConfirmed}
            >
              <Trash2 className="h-4 w-4" />
              Remove
            </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

