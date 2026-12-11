import React from "react";
import { AlertTriangle, X } from "lucide-react";

interface ErrorStateProps {
  message: string;
  onDismiss?: () => void;
}

export const ErrorState: React.FC<ErrorStateProps> = ({ message, onDismiss }) => {
  return (
    <div className="error-banner" role="alert">
      <div className="error-banner-body">
        <AlertTriangle size={16} aria-hidden="true" />
        <span>{message}</span>
      </div>
      {onDismiss && (
        <button type="button" className="icon-btn" onClick={onDismiss} aria-label="Dismiss error">
          <X size={14} />
        </button>
      )}
    </div>
  );
};
