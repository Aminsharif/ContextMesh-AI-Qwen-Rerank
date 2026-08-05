"use client";

import * as React from "react";
import { Progress } from "@/components/ui/progress";
import { cn } from "@/lib/utils";

function ProgressBar({
  className,
  value,
  ...props
}: React.ComponentProps<typeof Progress>) {
  return (
    <Progress
      value={value}
      className={cn("h-2", className)}
      {...props}
    />
  );
}

export { ProgressBar };
