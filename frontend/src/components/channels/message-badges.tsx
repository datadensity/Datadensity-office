import { Badge } from "@/components/ui/badge";
import { CHANNEL_LABEL, type Message, type MessageStatus, type Source } from "@/lib/api/channels";

type Tone = "neutral" | "accent" | "positive" | "negative";

const STATUS: Record<MessageStatus, [string, Tone]> = {
  RECEIVED: ["Queued", "neutral"],
  PROCESSING: ["Reading", "accent"],
  NEEDS_REVIEW: ["Needs you", "accent"],
  DONE: ["Handled", "positive"],
  IGNORED: ["Ignored", "neutral"],
  FAILED: ["Failed", "negative"],
};

export function MessageStatusBadge({
  message,
}: {
  message: Pick<Message, "processing_status" | "processing_error">;
}) {
  // Queued again after a failed attempt: it is being retried.
  if (message.processing_status === "RECEIVED" && message.processing_error) {
    return <Badge tone="accent">Retrying</Badge>;
  }
  const [label, tone] = STATUS[message.processing_status];
  return <Badge tone={tone}>{label}</Badge>;
}

/** The channel a message came from, as a quiet uppercase tag. */
export function ChannelTag({ channel }: { channel: Source }) {
  return (
    <span className="text-[10px] uppercase tracking-[0.16em] text-faint">
      {CHANNEL_LABEL[channel]}
    </span>
  );
}
