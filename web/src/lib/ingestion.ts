import type { DocumentRecord } from "@/types/document";

export function formatBytes(bytes: number) {
  if (!Number.isFinite(bytes)) return "0 B";
  const sizes = ["B", "KB", "MB", "GB", "TB"];
  const index = Math.min(
    Math.floor(Math.log(bytes) / Math.log(1024)),
    sizes.length - 1,
  );
  const value = bytes / Math.pow(1024, index);
  return `${value.toFixed(value < 10 && index > 0 ? 1 : 0)} ${sizes[index]}`;
}

export function createMockDocuments(): DocumentRecord[] {
  return [
    {
      id: "doc-1",
      name: "Q4-Research-Brief.pdf",
      size: "4.2 MB",
      chunks: 326,
      status: "Completed",
      progress: 100,
      type: "PDF",
      uploadedAt: "2 hours ago",
    },
    {
      id: "doc-2",
      name: "Customer-FAQs.docx",
      size: "1.1 MB",
      chunks: 94,
      status: "Processing",
      progress: 45,
      type: "DOCX",
      uploadedAt: "20 minutes ago",
    },
    {
      id: "doc-3",
      name: "https://docs.acme.ai",
      size: "—",
      chunks: 612,
      status: "Completed",
      progress: 100,
      type: "URL",
      uploadedAt: "Yesterday",
      source: "URL",
    },
  ];
}

export function formatTimestamp(value?: string | null) {
  if (!value) return "Just now";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Just now";
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
  }).format(date);
}
