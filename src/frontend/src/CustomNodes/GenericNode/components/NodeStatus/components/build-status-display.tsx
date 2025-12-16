import {
  RUN_TIMESTAMP_PREFIX,
  STATUS_BUILD,
  STATUS_BUILDING,
  STATUS_INACTIVE,
  STATUS_MISSING_FIELDS_ERROR,
} from "@/constants/constants";
import { BuildStatus } from "@/constants/enums";

const StatusMessage = ({ children, className = "text-foreground" }) => (
  <span className={`flex ${className}`}>{children}</span>
);

const TimeStamp = ({ prefix, time }) => (
  <div className="flex items-center text-sm text-secondary-foreground">
    <div>{prefix}</div>
    <div className="ml-1 text-secondary-foreground">{time}</div>
  </div>
);

const Duration = ({ duration }) => (
  <div className="flex items-center text-secondary-foreground">
    <div>Duration:</div>
    <div className="ml-1">{duration}</div>
  </div>
);

const ValidationDetails = ({
  validationString,
  lastRunTime,
  validationStatus,
}) => {
  // Check if there's an error in outputs
  const hasError = validationStatus?.data?.outputs && 
    Object.values(validationStatus.data.outputs).some((output: any) => 
      output?.type === "error" || output?.message?.errorMessage
    );
  
  return (
    <div className="max-h-100 px-1 py-2.5">
      <div className="flex max-h-80 flex-col gap-2">
        {validationString && (
          <div className={`break-words text-sm ${hasError ? "text-destructive" : "text-foreground"}`}>
            {validationString}
          </div>
        )}
        {!validationString && hasError && validationStatus?.data?.outputs && (
          // Fallback: extract error message directly if validationString is empty
          <div className="break-words text-sm text-destructive">
            {Object.values(validationStatus.data.outputs).map((output: any) => {
              if (output?.type === "error" || output?.message?.errorMessage) {
                return output.message?.errorMessage || output.message || "Error occurred";
              }
              return null;
            }).filter(Boolean).join("\n")}
          </div>
        )}
        {lastRunTime && (
          <TimeStamp prefix={RUN_TIMESTAMP_PREFIX} time={lastRunTime} />
        )}
        {validationStatus?.valid !== false && (
          <Duration duration={validationStatus?.data.duration} />
        )}
      </div>
    </div>
  );
};

const BuildStatusDisplay = ({
  buildStatus,
  validationStatus,
  validationString,
  lastRunTime,
}) => {
  if (buildStatus === BuildStatus.BUILDING) {
    return <StatusMessage>{STATUS_BUILDING}</StatusMessage>;
  }

  if (buildStatus === BuildStatus.INACTIVE) {
    return <StatusMessage>{STATUS_INACTIVE}</StatusMessage>;
  }

  if (buildStatus === BuildStatus.ERROR && !validationStatus) {
    // If the build status is error and there is no validation status, it means that it failed before building, so show the Missing Required Fields error message
    return <StatusMessage>{STATUS_MISSING_FIELDS_ERROR}</StatusMessage>;
  }

  if (!validationStatus) {
    return <StatusMessage>{STATUS_BUILD}</StatusMessage>;
  }

  // Check if this is an error status with error information
  const hasError = buildStatus === BuildStatus.ERROR || 
    (validationStatus && !validationStatus.valid) ||
    (validationStatus?.data?.outputs && 
     Object.values(validationStatus.data.outputs).some((output: any) => 
       output?.type === "error" || output?.message?.errorMessage
     ));

  // If we have an error but validationString is empty, try to extract it directly from outputs
  let errorMessageToShow = validationString;
  if (hasError && !errorMessageToShow && validationStatus?.data?.outputs) {
    const errorOutputs = Object.values(validationStatus.data.outputs).filter((output: any) => 
      output?.type === "error" || output?.message?.errorMessage
    );
    if (errorOutputs.length > 0) {
      errorMessageToShow = errorOutputs.map((output: any) => {
        if (output?.message?.errorMessage) {
          return output.message.errorMessage;
        } else if (typeof output?.message === "string") {
          return output.message;
        } else if (output?.errorMessage) {
          return output.errorMessage;
        }
        return "Error occurred";
      }).filter(Boolean).join("\n");
    }
  }

  if (hasError && errorMessageToShow) {
    // Show error message prominently
    return (
      <div className="max-h-100 px-1 py-2.5">
        <div className="flex max-h-80 flex-col gap-2">
          <div className="break-words text-sm text-destructive font-semibold">
            Error:
          </div>
          <div className="break-words text-sm text-destructive">
            {errorMessageToShow}
          </div>
          {lastRunTime && (
            <TimeStamp prefix={RUN_TIMESTAMP_PREFIX} time={lastRunTime} />
          )}
        </div>
      </div>
    );
  }

  return (
    <ValidationDetails
      validationString={validationString}
      lastRunTime={lastRunTime}
      validationStatus={validationStatus}
    />
  );
};

export default BuildStatusDisplay;
