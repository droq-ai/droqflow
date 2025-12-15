import { memo } from "react";
import { Handle, Position } from "@xyflow/react";
import { cn } from "../../utils/utils";

// Base node component with common styling
const BaseDroqNode = memo(({ 
  children, 
  className, 
  selected, 
  data, 
  type 
}: {
  children: React.ReactNode;
  className?: string;
  selected?: boolean;
  data: any;
  type: string;
}) => {
  const getNodeColor = (nodeType: string) => {
    switch (nodeType) {
      case 'source': return 'bg-green-50 border-green-200 text-green-800';
      case 'compute': return 'bg-blue-50 border-blue-200 text-blue-800';
      case 'condition': return 'bg-yellow-50 border-yellow-200 text-yellow-800';
      case 'merge': return 'bg-purple-50 border-purple-200 text-purple-800';
      case 'split': return 'bg-orange-50 border-orange-200 text-orange-800';
      case 'sink': return 'bg-red-50 border-red-200 text-red-800';
      default: return 'bg-gray-50 border-gray-200 text-gray-800';
    }
  };

  return (
    <div
      className={cn(
        "min-w-[200px] rounded-lg border-2 p-4 shadow-sm transition-all",
        getNodeColor(type),
        selected && "ring-2 ring-blue-500 ring-offset-2",
        className
      )}
    >
      {children}
    </div>
  );
});

// Source Node Component
export const DroqSourceNode = memo(({ data, selected }: { data: any; selected?: boolean }) => {
  return (
    <BaseDroqNode type="source" selected={selected} data={data}>
      <div className="flex items-center gap-2 mb-2">
        <div className="w-3 h-3 bg-green-500 rounded-full"></div>
        <span className="font-semibold text-sm">Source</span>
      </div>
      <div className="text-xs mb-2">
        <div className="font-medium">{data.name || 'Unnamed Source'}</div>
        <div className="text-gray-600">{data.operation || 'random'}</div>
      </div>
      <div className="text-xs text-gray-500">
        Output: {data.output || 'No output'}
      </div>
      
      {/* Output Handle */}
      <Handle
        type="source"
        position={Position.Right}
        className="w-3 h-3 bg-green-500 border-2 border-white"
        id="output"
      />
    </BaseDroqNode>
  );
});

// Compute Node Component
export const DroqComputeNode = memo(({ data, selected }: { data: any; selected?: boolean }) => {
  return (
    <BaseDroqNode type="compute" selected={selected} data={data}>
      <div className="flex items-center gap-2 mb-2">
        <div className="w-3 h-3 bg-blue-500 rounded-full"></div>
        <span className="font-semibold text-sm">Compute</span>
      </div>
      <div className="text-xs mb-2">
        <div className="font-medium">{data.name || 'Unnamed Agent'}</div>
        <div className="text-gray-600">{data.operation || 'process'}</div>
      </div>
      <div className="text-xs text-gray-500 mb-2">
        Inputs: {data.inputs?.length || 0}
      </div>
      <div className="text-xs text-gray-500">
        Output: {data.output || 'No output'}
      </div>
      
      {/* Input Handles */}
      {data.inputs?.map((input: string, index: number) => (
        <Handle
          key={`input-${index}`}
          type="target"
          position={Position.Left}
          className="w-3 h-3 bg-blue-500 border-2 border-white"
          id={`input-${index}`}
          style={{ top: `${20 + index * 20}px` }}
        />
      ))}
      
      {/* Output Handle */}
      <Handle
        type="source"
        position={Position.Right}
        className="w-3 h-3 bg-blue-500 border-2 border-white"
        id="output"
      />
    </BaseDroqNode>
  );
});

// Condition Node Component
export const DroqConditionNode = memo(({ data, selected }: { data: any; selected?: boolean }) => {
  return (
    <BaseDroqNode type="condition" selected={selected} data={data}>
      <div className="flex items-center gap-2 mb-2">
        <div className="w-3 h-3 bg-yellow-500 rounded-full"></div>
        <span className="font-semibold text-sm">Condition</span>
      </div>
      <div className="text-xs mb-2">
        <div className="font-medium">{data.name || 'Unnamed Condition'}</div>
        <div className="text-gray-600">{data.expression || 'true'}</div>
      </div>
      <div className="text-xs text-gray-500">
        Routes: {data.true_target || 'true'} / {data.false_target || 'false'}
      </div>
      
      {/* Input Handle */}
      <Handle
        type="target"
        position={Position.Left}
        className="w-3 h-3 bg-yellow-500 border-2 border-white"
        id="input"
      />
      
      {/* True Output Handle */}
      <Handle
        type="source"
        position={Position.Right}
        className="w-3 h-3 bg-green-500 border-2 border-white"
        id="true"
        style={{ top: '20px' }}
      />
      
      {/* False Output Handle */}
      <Handle
        type="source"
        position={Position.Right}
        className="w-3 h-3 bg-red-500 border-2 border-white"
        id="false"
        style={{ top: '40px' }}
      />
    </BaseDroqNode>
  );
});

// Merge Node Component
export const DroqMergeNode = memo(({ data, selected }: { data: any; selected?: boolean }) => {
  return (
    <BaseDroqNode type="merge" selected={selected} data={data}>
      <div className="flex items-center gap-2 mb-2">
        <div className="w-3 h-3 bg-purple-500 rounded-full"></div>
        <span className="font-semibold text-sm">Merge</span>
      </div>
      <div className="text-xs mb-2">
        <div className="font-medium">{data.name || 'Unnamed Merge'}</div>
        <div className="text-gray-600">{data.strategy || 'wait_all'}</div>
      </div>
      <div className="text-xs text-gray-500 mb-2">
        Inputs: {data.inputs?.length || 0}
      </div>
      <div className="text-xs text-gray-500">
        Output: {data.output || 'No output'}
      </div>
      
      {/* Input Handles */}
      {data.inputs?.map((input: string, index: number) => (
        <Handle
          key={`input-${index}`}
          type="target"
          position={Position.Left}
          className="w-3 h-3 bg-purple-500 border-2 border-white"
          id={`input-${index}`}
          style={{ top: `${20 + index * 20}px` }}
        />
      ))}
      
      {/* Output Handle */}
      <Handle
        type="source"
        position={Position.Right}
        className="w-3 h-3 bg-purple-500 border-2 border-white"
        id="output"
      />
    </BaseDroqNode>
  );
});

// Split Node Component
export const DroqSplitNode = memo(({ data, selected }: { data: any; selected?: boolean }) => {
  return (
    <BaseDroqNode type="split" selected={selected} data={data}>
      <div className="flex items-center gap-2 mb-2">
        <div className="w-3 h-3 bg-orange-500 rounded-full"></div>
        <span className="font-semibold text-sm">Split</span>
      </div>
      <div className="text-xs mb-2">
        <div className="font-medium">{data.name || 'Unnamed Split'}</div>
        <div className="text-gray-600">{data.broadcast_mode ? 'broadcast' : 'conditional'}</div>
      </div>
      <div className="text-xs text-gray-500 mb-2">
        Rules: {data.rules?.length || 0}
      </div>
      <div className="text-xs text-gray-500">
        Input: {data.input || 'No input'}
      </div>
      
      {/* Input Handle */}
      <Handle
        type="target"
        position={Position.Left}
        className="w-3 h-3 bg-orange-500 border-2 border-white"
        id="input"
      />
      
      {/* Output Handles based on rules */}
      {data.rules?.map((rule: any, index: number) => (
        <Handle
          key={`output-${index}`}
          type="source"
          position={Position.Right}
          className="w-3 h-3 bg-orange-500 border-2 border-white"
          id={`output-${index}`}
          style={{ top: `${20 + index * 20}px` }}
        />
      ))}
    </BaseDroqNode>
  );
});

// Sink Node Component
export const DroqSinkNode = memo(({ data, selected }: { data: any; selected?: boolean }) => {
  return (
    <BaseDroqNode type="sink" selected={selected} data={data}>
      <div className="flex items-center gap-2 mb-2">
        <div className="w-3 h-3 bg-red-500 rounded-full"></div>
        <span className="font-semibold text-sm">Sink</span>
      </div>
      <div className="text-xs mb-2">
        <div className="font-medium">{data.name || 'Unnamed Sink'}</div>
        <div className="text-gray-600">{data.operation || 'output'}</div>
      </div>
      <div className="text-xs text-gray-500">
        Inputs: {data.inputs?.length || 0}
      </div>
      
      {/* Input Handles */}
      {data.inputs?.map((input: string, index: number) => (
        <Handle
          key={`input-${index}`}
          type="target"
          position={Position.Left}
          className="w-3 h-3 bg-red-500 border-2 border-white"
          id={`input-${index}`}
          style={{ top: `${20 + index * 20}px` }}
        />
      ))}
    </BaseDroqNode>
  );
});

// Export all node types
export const droqNodeTypes = {
  droqSource: DroqSourceNode,
  droqCompute: DroqComputeNode,
  droqCondition: DroqConditionNode,
  droqMerge: DroqMergeNode,
  droqSplit: DroqSplitNode,
  droqSink: DroqSinkNode,
};
