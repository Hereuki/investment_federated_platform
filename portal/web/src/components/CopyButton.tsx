import { ActionIcon, Tooltip } from "@mantine/core";
import { useState } from "react";
import { IconCheck, IconCopy } from "../theme/icons";

/** Copies a reference (an audit id) to the clipboard. Nothing else is ever copied. */
export function CopyButton({ value }: { value: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };
  return (
    <Tooltip label={copied ? "Copied" : "Copy"} withArrow>
      <ActionIcon
        variant="subtle"
        color="gray"
        size="sm"
        className="copy"
        onClick={() => void copy()}
        aria-label={`Copy ${value}`}
      >
        {copied ? <IconCheck size={14} /> : <IconCopy size={14} />}
      </ActionIcon>
    </Tooltip>
  );
}
