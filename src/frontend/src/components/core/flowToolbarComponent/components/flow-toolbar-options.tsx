import type { Dispatch, SetStateAction } from "react";
import useFlowStore from "@/stores/flowStore";
import PublishDropdown from "./deploy-dropdown";
import PlaygroundButton from "./playground-button";
import RunBackgroundButton from "./run-background-button";
import RetryToggleButton from "./retry-toggle-button";

type FlowToolbarOptionsProps = {
  open: boolean;
  setOpen: Dispatch<SetStateAction<boolean>>;
  openApiModal: boolean;
  setOpenApiModal: Dispatch<SetStateAction<boolean>>;
};
const FlowToolbarOptions = ({
  open,
  setOpen,
  openApiModal,
  setOpenApiModal,
}: FlowToolbarOptionsProps) => {
  const currentFlow = useFlowStore((state) => state.currentFlow);
  const workflowName = currentFlow?.name;
  const userId = currentFlow?.user_id?.toString();
  // track flow changes if needed

  return (
    <div className="flex items-center gap-1.5">
      {/* PlaygroundButton (Play button) hidden */}
      {/* <div className="flex h-full w-full gap-1.5 rounded-sm transition-all">
        <PlaygroundButton
          open={open}
          setOpen={setOpen}
          canvasOpen
        />
      </div> */}
      <RunBackgroundButton />
      <RetryToggleButton />
      <PublishDropdown
        openApiModal={openApiModal}
        setOpenApiModal={setOpenApiModal}
      />
    </div>
  );
};

export default FlowToolbarOptions;
