import { DialogClose } from "@radix-ui/react-dialog";
import { AlertTriangle, Square, Trash2 } from "lucide-react";
import ForwardedIconComponent from "@/components/common/genericIconComponent";
import { Button } from "../../components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "../../components/ui/dialog";

export default function StopWorkflowConfirmationModal({
  children,
  onConfirm,
  workflowName,
  asChild,
  open,
  setOpen,
}: {
  children?: JSX.Element;
  onConfirm: (e: React.MouseEvent<HTMLButtonElement, MouseEvent>) => void;
  workflowName?: string;
  asChild?: boolean;
  open?: boolean;
  setOpen?: (open: boolean) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild={!children ? true : asChild} tabIndex={-1}>
        {children ?? <></>}
      </DialogTrigger>
      <DialogContent className="sm:max-w-[500px]">
        <DialogHeader>
          <DialogTitle>
            <div className="flex items-center gap-2">
              <AlertTriangle
                className="h-6 w-6 text-destructive"
                strokeWidth={1.5}
              />
              <span>Stop and Clean Up Workflow</span>
            </div>
          </DialogTitle>
          <DialogDescription className="pt-2">
            Are you sure you want to stop and clean up the workflow{" "}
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
                <p className="font-semibold">This action will:</p>
                <ul className="list-disc list-inside space-y-1 text-muted-foreground ml-2">
                  <li>Delete the Kubernetes namespace and all resources</li>
                  <li>Remove all artifacts and generated files</li>
                  <li>Delete all deployment logs</li>
                  <li>Clean up all workflow data</li>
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
        </div>
        <DialogFooter>
          <DialogClose asChild>
            <Button
              onClick={(e) => e.stopPropagation()}
              className="mr-1"
              variant="outline"
              data-testid="btn_cancel_stop_workflow_modal"
            >
              Cancel
            </Button>
          </DialogClose>
          <DialogClose asChild>
            <Button
              type="submit"
              variant="destructive"
              onClick={(e) => {
                onConfirm(e);
              }}
              data-testid="btn_confirm_stop_workflow_modal"
              className="gap-2"
            >
              <Square className="h-4 w-4" />
              Stop and Clean Up
            </Button>
          </DialogClose>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

