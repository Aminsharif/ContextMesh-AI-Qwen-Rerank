"use client";

import * as React from "react";
import * as SwitchPrimitive from "@radix-ui/react-switch";

import { cn } from "@/lib/utils";

function Switch({
  className,
  onCheckedChange,
  checked,
  ...props
}: React.ComponentProps<typeof SwitchPrimitive.Root>) {
  const lastChecked = React.useRef(checked);
  React.useEffect(() => {
    lastChecked.current = checked;
  }, [checked]);

  const handleCheckedChange = React.useCallback(
    (value: boolean) => {
      if (typeof lastChecked.current === "boolean" && value === lastChecked.current)
        return;
      lastChecked.current = value;
      onCheckedChange?.(value);
    },
    [onCheckedChange],
  );

  return (
    <SwitchPrimitive.Root
      data-slot="switch"
      className={cn(
        "peer data-[state=checked]:bg-primary data-[state=unchecked]:bg-input focus-visible:border-ring focus-visible:ring-ring/50 inline-flex h-5 w-9 shrink-0 items-center rounded-full border-2 border-transparent shadow-xs transition-all outline-none focus-visible:ring-[3px] disabled:cursor-not-allowed disabled:opacity-50",
        className,
      )}
      type="button"
      checked={checked}
      onCheckedChange={handleCheckedChange}
      {...props}
    >
      <SwitchPrimitive.Thumb
        data-slot="switch-thumb"
        className={cn(
          "bg-background pointer-events-none block size-4 rounded-full shadow-lg ring-0 transition-transform data-[state=checked]:translate-x-4 data-[state=unchecked]:translate-x-0",
        )}
      />
    </SwitchPrimitive.Root>
  );
}

export { Switch };
