import React from 'react';

interface DroqFlowLogoProps {
  className?: string;
  title?: string;
}

const DroqFlowLogo: React.FC<DroqFlowLogoProps> = ({ className = "h-8 w-8", title = "DroqFlow logo" }) => {
  return (
    <svg
      className={className}
      viewBox="0 0 100 100"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
    >
      <title>{title}</title>
      {/* Main D shape outline */}
      <path
        d="M20 20 L20 80 L60 80 Q80 80 80 50 Q80 20 60 20 L20 20 Z"
        stroke="currentColor"
        strokeWidth="4"
        fill="none"
        className="text-foreground"
      />
      
      {/* Teal dot (upper-left) */}
      <circle
        cx="35"
        cy="35"
        r="6"
        fill="#14B8A6"
        className="dark:fill-teal-400"
      />
      
      {/* Purple dot (lower-left) */}
      <circle
        cx="35"
        cy="65"
        r="6"
        fill="#8B5CF6"
        className="dark:fill-purple-400"
      />
      
      {/* Light blue dot (middle-right) */}
      <circle
        cx="65"
        cy="50"
        r="6"
        fill="#3B82F6"
        className="dark:fill-blue-400"
      />
      
      {/* Upper horizontal line */}
      <line
        x1="25"
        y1="35"
        x2="35"
        y2="35"
        stroke="currentColor"
        strokeWidth="2"
        className="text-foreground"
      />
      
      {/* Lower horizontal line */}
      <line
        x1="25"
        y1="65"
        x2="35"
        y2="65"
        stroke="currentColor"
        strokeWidth="2"
        className="text-foreground"
      />
      
      {/* Chevron arrow */}
      <path
        d="M45 45 L50 50 L45 55"
        stroke="currentColor"
        strokeWidth="2"
        fill="none"
        className="text-foreground"
      />
    </svg>
  );
};

export default DroqFlowLogo;
