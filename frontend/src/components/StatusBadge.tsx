import React from "react";

export type BadgeTone = "neutral" | "amber" | "green" | "red" | "cyan";

interface StatusBadgeProps {
  label: string;
  tone?: BadgeTone;
  mono?: boolean;
}

const TONE_CLASS: Record<BadgeTone, string> = {
  neutral: "badge-neutral",
  amber: "badge-amber",
  green: "badge-green",
  red: "badge-red",
  cyan: "badge-cyan",
};

export const StatusBadge: React.FC<StatusBadgeProps> = ({ label, tone = "neutral", mono = false }) => {
  return (
    <span className={`status-badge ${TONE_CLASS[tone]} ${mono ? "mono" : ""}`}>
      {label}
    </span>
  );
};
