import { useEffect, useRef, useState, useCallback } from "react";
import type { ComponentStatusesResponse } from "@/controllers/API/queries/jobs/use-get-component-statuses";

/**
 * Hook to stream component execution statuses via Server-Sent Events (SSE).
 * This replaces polling with real-time event streaming for better performance.
 * 
 * @param runId - The workflow run identifier (Celery job ID)
 * @param enabled - Whether to enable the stream
 * @param onUpdate - Callback when status updates are received
 * @param onError - Callback when an error occurs
 * @param onEnd - Callback when the stream ends (execution completed)
 */
export function useComponentStatusStream(
  runId: string | null,
  enabled: boolean,
  onUpdate?: (data: ComponentStatusesResponse) => void,
  onError?: (error: Error) => void,
  onEnd?: (status: string) => void
) {
  const [data, setData] = useState<ComponentStatusesResponse | null>(null);
  const [isConnected, setIsConnected] = useState(false);
  const eventSourceRef = useRef<EventSource | null>(null);
  const onUpdateRef = useRef(onUpdate);
  const onErrorRef = useRef(onError);
  const onEndRef = useRef(onEnd);
  const streamEndedRef = useRef<boolean>(false); // Track if we've received the "end" event

  // Keep refs updated
  useEffect(() => {
    onUpdateRef.current = onUpdate;
    onErrorRef.current = onError;
    onEndRef.current = onEnd;
  }, [onUpdate, onError, onEnd]);

  useEffect(() => {
    if (!enabled || !runId) {
      // Close existing connection if disabled
      if (eventSourceRef.current) {
        eventSourceRef.current.close();
        eventSourceRef.current = null;
        setIsConnected(false);
      }
      return;
    }

    // Build SSE URL
    const apiBaseUrl = window.location.origin;
    const streamUrl = `${apiBaseUrl}/api/v1/component-status/${runId}/stream`;

    console.log(`[useComponentStatusStream] Connecting to SSE stream: ${streamUrl}`);

    // Create EventSource connection
    const eventSource = new EventSource(streamUrl, {
      withCredentials: true, // Include cookies for authentication
    });

    eventSourceRef.current = eventSource;
    setIsConnected(true);

    // Handle incoming data events
    eventSource.onmessage = (event) => {
      try {
        const statusData = JSON.parse(event.data) as ComponentStatusesResponse;
        console.log(`[useComponentStatusStream] Received status update:`, {
          runId,
          componentCount: statusData.components.length,
          statuses: statusData.components.map(c => `${c.component_id}: ${c.status}`).slice(0, 5),
        });

        setData(statusData);
        
        // Call update callback
        if (onUpdateRef.current) {
          onUpdateRef.current(statusData);
        }
      } catch (error) {
        console.error("[useComponentStatusStream] Error parsing SSE data:", error);
        if (onErrorRef.current) {
          onErrorRef.current(error as Error);
        }
      }
    };

    // Handle 'end' event (execution completed)
    eventSource.addEventListener("end", (event) => {
      try {
        const endData = JSON.parse(event.data) as { status: string };
        console.log(`[useComponentStatusStream] Stream ended with status: ${endData.status}`);
        
        // Mark stream as ended to ignore subsequent error events
        streamEndedRef.current = true;
        
        if (onEndRef.current) {
          onEndRef.current(endData.status);
        }
        
        // Close connection immediately - server has already closed it
        // No need to wait, the "end" event means the stream is done
        if (eventSourceRef.current) {
          eventSourceRef.current.close();
          eventSourceRef.current = null;
          setIsConnected(false);
        }
      } catch (error) {
        console.error("[useComponentStatusStream] Error parsing end event:", error);
      }
    });

    // Handle 'error' event (custom error events from server with data)
    eventSource.addEventListener("error", (event) => {
      // Check if this is a MessageEvent with data (custom error event from server)
      if (event instanceof MessageEvent && event.data) {
        try {
          const errorData = JSON.parse(event.data) as { error: string };
          console.error(`[useComponentStatusStream] Stream error: ${errorData.error}`);
          
          const error = new Error(errorData.error);
          if (onErrorRef.current) {
            onErrorRef.current(error);
          }
        } catch (parseError) {
          console.error("[useComponentStatusStream] Error parsing error event data:", parseError);
          if (onErrorRef.current) {
            onErrorRef.current(new Error("Stream error (unable to parse error data)"));
          }
        }
      } else {
        // Generic error event without data - handled by onerror handler below
        console.log("[useComponentStatusStream] Generic error event (no data)");
      }
    });

    // Handle general connection errors
    eventSource.onerror = (error) => {
      // Ignore errors if we've already received the "end" event
      // The server closes the connection after sending "end", which triggers this error
      if (streamEndedRef.current) {
        console.log("[useComponentStatusStream] Ignoring error after stream ended (expected behavior)");
        return;
      }
      
      console.error("[useComponentStatusStream] EventSource error:", error);
      
      // Check readyState to determine error type
      if (eventSource.readyState === EventSource.CLOSED) {
        console.log("[useComponentStatusStream] Stream closed");
        setIsConnected(false);
      } else if (eventSource.readyState === EventSource.CONNECTING) {
        console.log("[useComponentStatusStream] Reconnecting...");
        // Don't try to reconnect if stream has ended
        if (streamEndedRef.current) {
          if (eventSourceRef.current) {
            eventSourceRef.current.close();
            eventSourceRef.current = null;
            setIsConnected(false);
          }
        }
      } else {
        console.error("[useComponentStatusStream] Connection error");
        if (onErrorRef.current) {
          onErrorRef.current(new Error("SSE connection error"));
        }
      }
    };

    // Cleanup on unmount or when dependencies change
    return () => {
      console.log(`[useComponentStatusStream] Cleaning up SSE connection for runId: ${runId}`);
      if (eventSourceRef.current) {
        eventSourceRef.current.close();
        eventSourceRef.current = null;
        setIsConnected(false);
      }
    };
  }, [enabled, runId]);

  return {
    data,
    isConnected,
    reconnect: useCallback(() => {
      if (eventSourceRef.current) {
        eventSourceRef.current.close();
        eventSourceRef.current = null;
        setIsConnected(false);
      }
      // Trigger reconnection by updating a dependency
      // This is handled by the useEffect dependency array
    }, []),
  };
}

