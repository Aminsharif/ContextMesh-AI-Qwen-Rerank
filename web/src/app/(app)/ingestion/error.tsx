"use client";

import { useEffect } from "react";
import { Button } from "@/components/ui/button";

export default function Error({
  error,
  reset,
}: {
  error: Error;
  reset: () => void;
}) {
  useEffect(() => {
    void error;
  }, [error]);

  return (
    <div className="min-h-screen bg-gray-50">
      <div className="mx-auto flex max-w-2xl flex-col items-center gap-4 p-10 text-center">
        <p className="text-sm text-muted-foreground">Something went wrong</p>
        <h1 className="text-2xl font-semibold">
          We could not load ingestion data
        </h1>
        <Button variant="brand" onClick={reset}>
          Try again
        </Button>
      </div>
    </div>
  );
}
