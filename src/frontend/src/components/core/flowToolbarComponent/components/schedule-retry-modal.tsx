import { useState, useEffect, useRef } from "react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import ForwardedIconComponent from "@/components/common/genericIconComponent";

export interface ScheduleConfig {
  enabled: boolean;
  interval: number; // in minutes
}

interface ScheduleRetryModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  flowId: string | null;
  onSave: (config: ScheduleConfig) => void;
  initialConfig?: ScheduleConfig;
}

// Generate intervals from 5 minutes to 24 hours
const generateIntervals = () => {
  const intervals: number[] = [];
  
  // 5, 10, 15, 20, 25, 30 minutes
  for (let i = 5; i <= 30; i += 5) {
    intervals.push(i);
  }
  
  // 45 minutes
  intervals.push(45);
  
  // 1, 2, 3, 4, 5, 6, 8, 12, 18, 24 hours
  const hours = [1, 2, 3, 4, 5, 6, 8, 12, 18, 24];
  hours.forEach(h => intervals.push(h * 60));
  
  return intervals;
};

const INTERVALS = generateIntervals();

const formatInterval = (minutes: number): string => {
  if (minutes < 60) {
    return `${minutes}m`;
  } else if (minutes < 1440) {
    const hours = minutes / 60;
    return hours === 1 ? "1h" : `${hours}h`;
  } else {
    return "24h";
  }
};

const formatIntervalLabel = (minutes: number): string => {
  if (minutes < 60) {
    return `Every ${minutes} ${minutes === 1 ? "minute" : "minutes"}`;
  } else if (minutes < 1440) {
    const hours = minutes / 60;
    return `Every ${hours} ${hours === 1 ? "hour" : "hours"}`;
  } else {
    return "Every 24 hours";
  }
};

export default function ScheduleRetryModal({
  open,
  onOpenChange,
  flowId,
  onSave,
  initialConfig,
}: ScheduleRetryModalProps) {
  const [selectedInterval, setSelectedInterval] = useState<number>(
    initialConfig?.interval || 30
  );
  const [scrollPosition, setScrollPosition] = useState(0);
  const scrollContainerRef = useRef<HTMLDivElement>(null);
  const itemHeight = 60; // Height of each item in pixels
  const visibleItems = 5; // Number of visible items

  useEffect(() => {
    if (initialConfig) {
      setSelectedInterval(initialConfig.interval);
    }
  }, [initialConfig]);

  // Find the index of the selected interval
  const selectedIndex = INTERVALS.findIndex(interval => interval === selectedInterval);
  const defaultIndex = selectedIndex >= 0 ? selectedIndex : INTERVALS.findIndex(i => i >= 30);

  useEffect(() => {
    if (scrollContainerRef.current && open) {
      const index = selectedIndex >= 0 ? selectedIndex : defaultIndex;
      const position = index * itemHeight;
      scrollContainerRef.current.scrollTop = position;
      setScrollPosition(position);
    }
  }, [open, selectedIndex, defaultIndex]);

  const handleScroll = (e: React.UIEvent<HTMLDivElement>) => {
    const scrollTop = e.currentTarget.scrollTop;
    setScrollPosition(scrollTop);
    
    // Calculate which item is in the center (accounting for padding)
    const adjustedScroll = scrollTop;
    const centerIndex = Math.round(adjustedScroll / itemHeight);
    const clampedIndex = Math.max(0, Math.min(centerIndex, INTERVALS.length - 1));
    
    if (INTERVALS[clampedIndex] !== selectedInterval) {
      setSelectedInterval(INTERVALS[clampedIndex]);
    }
  };

  const handleSave = () => {
    onSave({
      enabled: true,
      interval: selectedInterval,
    });
    onOpenChange(false);
  };

  const handleCancel = () => {
    onOpenChange(false);
  };

  const scrollToIndex = (index: number) => {
    if (scrollContainerRef.current) {
      const position = index * itemHeight;
      scrollContainerRef.current.scrollTo({
        top: position,
        behavior: "smooth",
      });
      setSelectedInterval(INTERVALS[index]);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[400px]">
        <DialogHeader>
          <div className="flex items-center gap-2">
            <div className="p-2 rounded-lg bg-primary/10 border border-primary/20">
              <ForwardedIconComponent name="Clock" className="h-5 w-5 text-primary" />
            </div>
            <div>
              <DialogTitle className="text-lg font-bold">Schedule Auto Re-run</DialogTitle>
              <DialogDescription className="text-sm text-muted-foreground mt-1">
                Roll to select re-run interval
              </DialogDescription>
            </div>
          </div>
        </DialogHeader>

        <div className="py-6">
          {/* Roller Container */}
          <div className="relative">
            {/* Selection Indicator */}
            <div className="absolute left-0 right-0 top-1/2 -translate-y-1/2 h-[60px] border-t-2 border-b-2 border-primary/50 bg-primary/5 rounded-lg pointer-events-none z-10" />
            
            {/* Roller */}
            <div
              ref={scrollContainerRef}
              onScroll={handleScroll}
              className="relative h-[300px] overflow-y-scroll snap-y snap-mandatory [&::-webkit-scrollbar]:hidden"
              style={{
                scrollSnapType: "y mandatory",
                scrollbarWidth: "none",
                msOverflowStyle: "none",
              }}
            >
              {/* Padding at top */}
              <div className="h-[120px]" />
              
              {/* Interval Items */}
              {INTERVALS.map((interval, index) => {
                const isSelected = interval === selectedInterval;
                // Calculate distance from center (accounting for padding offset)
                const itemPosition = index * itemHeight;
                const centerPosition = scrollPosition;
                const distance = Math.abs((centerPosition - itemPosition) / itemHeight);
                const opacity = Math.max(0.3, 1 - distance * 0.4);
                const scale = isSelected ? 1 : Math.max(0.8, 1 - distance * 0.15);
                
                return (
                  <div
                    key={interval}
                    className="h-[60px] flex items-center justify-center snap-center cursor-pointer transition-all"
                    style={{
                      opacity,
                      transform: `scale(${scale})`,
                    }}
                    onClick={() => scrollToIndex(index)}
                  >
                    <div className="text-center">
                      <div className={`text-3xl font-bold transition-colors ${
                        isSelected ? "text-primary" : "text-muted-foreground"
                      }`}>
                        {formatInterval(interval)}
                      </div>
                      <div className={`text-xs mt-1 transition-colors ${
                        isSelected ? "text-primary/80" : "text-muted-foreground/60"
                      }`}>
                        {formatIntervalLabel(interval)}
                      </div>
                    </div>
                  </div>
                );
              })}
              
              {/* Padding at bottom */}
              <div className="h-[120px]" />
            </div>
          </div>

          {/* Selected Interval Display */}
          <div className="mt-6 p-4 rounded-lg bg-primary/5 border border-primary/20">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <ForwardedIconComponent name="Clock" className="h-4 w-4 text-primary" />
                <span className="text-sm font-semibold text-foreground">Selected Interval</span>
              </div>
              <div className="text-right">
                <div className="text-lg font-bold text-primary">
                  {formatInterval(selectedInterval)}
                </div>
                <div className="text-xs text-muted-foreground">
                  {formatIntervalLabel(selectedInterval)}
                </div>
              </div>
            </div>
          </div>

          {/* Info Section */}
          <div className="mt-4 p-3 rounded-lg bg-muted/30 border border-border/50">
            <div className="flex items-start gap-2">
              <ForwardedIconComponent name="Info" className="h-4 w-4 text-muted-foreground mt-0.5 flex-shrink-0" />
              <div className="text-xs text-muted-foreground leading-relaxed">
                <p className="font-semibold text-foreground mb-1">How it works:</p>
                <ul className="list-disc list-inside space-y-1 ml-1">
                  <li>The workflow will automatically re-run at the selected interval</li>
                  <li>Each run will use the same input configuration</li>
                  <li>You can disable this schedule at any time</li>
                </ul>
              </div>
            </div>
          </div>
        </div>

        <DialogFooter className="gap-2">
          <Button variant="outline" onClick={handleCancel}>
            Cancel
          </Button>
          <Button onClick={handleSave} className="gap-2">
            <ForwardedIconComponent name="Check" className="h-4 w-4" />
            Save Schedule
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

