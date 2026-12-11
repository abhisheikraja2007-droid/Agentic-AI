import React from "react";
import { Loader2 } from "lucide-react";

interface LoadingStateProps {
  message: string;
}

export const LoadingState: React.FC<LoadingStateProps> = ({ message }) => {
  return (
    <div className="loading-state" role="status" aria-live="polite">
      <Loader2 size={16} className="spin" aria-hidden="true" />
      <span>{message}</span>
    </div>
  );
};
