// A screen or a part of one that is loading: a small spinner and one line of text (branch 38).

import { Center, Loader, Stack, Text } from "@mantine/core";

export function Waiting({ text }: { text: string }) {
  return (
    <Center py="xl">
      <Stack align="center" gap="sm">
        <Loader size="sm" aria-hidden="true" />
        <Text c="dimmed" size="sm">
          {text}
        </Text>
      </Stack>
    </Center>
  );
}
