import { useState, useEffect } from "react";
import ForwardedIconComponent from "@/components/common/genericIconComponent";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import useFlowStore from "@/stores/flowStore";
import ScheduleRetryModal, { ScheduleConfig } from "./schedule-retry-modal";

const RETRY_ENABLED_KEY = "workflow_retry_enabled";
const SCHEDULE_CONFIG_KEY = "workflow_schedule_config";

export default function RetryToggleButton() {
  const currentFlow = useFlowStore((state) => state.currentFlow);
  const flowId = currentFlow?.id;
  const [showScheduleModal, setShowScheduleModal] = useState(false);
  
  // Load retry_enabled from localStorage (per flow)
  const [retryEnabled, setRetryEnabled] = useState<boolean>(() => {
    if (!flowId) return false;
    const stored = localStorage.getItem(`${RETRY_ENABLED_KEY}_${flowId}`);
    return stored === "true";
  });

  // Load schedule config from localStorage (per flow)
  const [scheduleConfig, setScheduleConfig] = useState<ScheduleConfig | null>(() => {
    if (!flowId) return null;
    try {
      const stored = localStorage.getItem(`${SCHEDULE_CONFIG_KEY}_${flowId}`);
      return stored ? JSON.parse(stored) : null;
    } catch {
      return null;
    }
  });

  // Update localStorage when retryEnabled changes
  useEffect(() => {
    if (flowId) {
      localStorage.setItem(`${RETRY_ENABLED_KEY}_${flowId}`, String(retryEnabled));
    }
  }, [retryEnabled, flowId]);

  // Update localStorage when scheduleConfig changes
  useEffect(() => {
    if (flowId) {
      if (scheduleConfig) {
        localStorage.setItem(`${SCHEDULE_CONFIG_KEY}_${flowId}`, JSON.stringify(scheduleConfig));
      } else {
        localStorage.removeItem(`${SCHEDULE_CONFIG_KEY}_${flowId}`);
      }
    }
  }, [scheduleConfig, flowId]);

  // Reset when flow changes
  useEffect(() => {
    if (flowId) {
      const stored = localStorage.getItem(`${RETRY_ENABLED_KEY}_${flowId}`);
      setRetryEnabled(stored === "true");
      
      try {
        const scheduleStored = localStorage.getItem(`${SCHEDULE_CONFIG_KEY}_${flowId}`);
        setScheduleConfig(scheduleStored ? JSON.parse(scheduleStored) : null);
      } catch {
        setScheduleConfig(null);
      }
    } else {
      setRetryEnabled(false);
      setScheduleConfig(null);
    }
  }, [flowId]);

  const handleToggle = (checked: boolean) => {
    if (checked) {
      // When enabling, show the schedule modal
      setShowScheduleModal(true);
    } else {
      // When disabling, clear both retry and schedule
      setRetryEnabled(false);
      setScheduleConfig(null);
    }
  };

  const handleScheduleSave = (config: ScheduleConfig) => {
    setScheduleConfig(config);
    setRetryEnabled(true);
    setShowScheduleModal(false);
  };

  const getTooltipText = () => {
    if (scheduleConfig?.enabled) {
      const intervalText = scheduleConfig.interval < 60
        ? `${scheduleConfig.interval} minutes`
        : scheduleConfig.interval < 1440
        ? `${scheduleConfig.interval / 60} hours`
        : "24 hours";
      return `Auto re-run enabled: Workflow will re-run every ${intervalText}`;
    }
    if (retryEnabled) {
      return "Auto-retry enabled: Workflow will automatically retry on failure";
    }
    return "Auto-retry disabled: Click to enable automatic retry on failure";
  };

  const getDisplayText = () => {
    if (scheduleConfig?.enabled) {
      if (scheduleConfig.interval < 60) {
        return `${scheduleConfig.interval}m`;
      } else if (scheduleConfig.interval < 1440) {
        return `${scheduleConfig.interval / 60}h`;
      } else {
        return "24h";
      }
    }
    return null;
  };

  return (
    <>
      <TooltipProvider>
        <Tooltip>
          <TooltipTrigger asChild>
            <div className="flex items-center gap-2 px-2 py-1 rounded-md hover:bg-accent">
              <ForwardedIconComponent
                name={scheduleConfig?.enabled ? "Clock" : "RotateCw"}
                className={`h-4 w-4 ${retryEnabled || scheduleConfig?.enabled ? "text-primary" : "text-muted-foreground"}`}
              />
              <Switch
                checked={retryEnabled || (scheduleConfig?.enabled ?? false)}
                onCheckedChange={handleToggle}
                className="scale-75"
                data-testid="retry-toggle"
              />
              {scheduleConfig?.enabled && (
                <>
                  <span className="text-xs font-semibold text-primary px-1.5 py-0.5 rounded bg-primary/10">
                    {getDisplayText()}
                  </span>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="h-6 w-6 p-0"
                    onClick={(e) => {
                      e.stopPropagation();
                      setShowScheduleModal(true);
                    }}
                    data-testid="edit-schedule-button"
                  >
                    <ForwardedIconComponent name="Settings" className="h-3 w-3 text-muted-foreground hover:text-primary" />
                  </Button>
                </>
              )}
            </div>
          </TooltipTrigger>
          <TooltipContent>
            <p>{getTooltipText()}</p>
            {scheduleConfig?.enabled && (
              <p className="text-xs mt-1 text-muted-foreground">
                Click the settings icon to edit schedule
              </p>
            )}
          </TooltipContent>
        </Tooltip>
      </TooltipProvider>

      <ScheduleRetryModal
        open={showScheduleModal}
        onOpenChange={setShowScheduleModal}
        flowId={flowId}
        onSave={handleScheduleSave}
        initialConfig={scheduleConfig || undefined}
      />
    </>
  );
}

// Export function to get retry enabled state for a flow
export function getRetryEnabled(flowId: string | null | undefined): boolean {
  if (!flowId) return false;
  const stored = localStorage.getItem(`${RETRY_ENABLED_KEY}_${flowId}`);
  return stored === "true";
}

// Export function to get schedule config for a flow
export function getScheduleConfig(flowId: string | null | undefined): ScheduleConfig | null {
  if (!flowId) return null;
  try {
    const stored = localStorage.getItem(`${SCHEDULE_CONFIG_KEY}_${flowId}`);
    return stored ? JSON.parse(stored) : null;
  } catch {
    return null;
  }
}
