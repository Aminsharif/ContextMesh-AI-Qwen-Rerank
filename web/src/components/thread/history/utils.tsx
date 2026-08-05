import { isToday, isYesterday, subDays, isWithinInterval } from "date-fns";
import { Thread } from "@langchain/langgraph-sdk";

export function groupThreads(threads: Thread[]) {
  const today = new Date();
  const yesterday = subDays(today, 1);
  const sevenDaysAgo = subDays(today, 7);

  const todayThreads = threads
    .filter((thread) => isToday(new Date(thread.created_at)))
    .sort(
      (a, b) =>
        new Date(b.created_at).getTime() - new Date(a.created_at).getTime(),
    );

  const yesterdayThreads = threads
    .filter((thread) => isYesterday(new Date(thread.created_at)))
    .sort(
      (a, b) =>
        new Date(b.created_at).getTime() - new Date(a.created_at).getTime(),
    );

  const lastSevenDaysThreads = threads
    .filter((thread) =>
      isWithinInterval(new Date(thread.created_at), {
        start: sevenDaysAgo,
        end: yesterday,
      }),
    )
    .sort(
      (a, b) =>
        new Date(b.created_at).getTime() - new Date(a.created_at).getTime(),
    );

  const olderThreads = threads
    .filter((thread) => new Date(thread.created_at) < sevenDaysAgo)
    .sort(
      (a, b) =>
        new Date(b.created_at).getTime() - new Date(a.created_at).getTime(),
    );

  return {
    today: todayThreads,
    yesterday: yesterdayThreads,
    lastSevenDays: lastSevenDaysThreads,
    older: olderThreads,
  };
}

export function prettifyDateLabel(group: string): string {
  switch (group) {
    case "today":
      return "Today";
    case "yesterday":
      return "Yesterday";
    case "lastSevenDays":
      return "Last 7 days";
    case "older":
      return "Older";
    default:
      return group;
  }
}
