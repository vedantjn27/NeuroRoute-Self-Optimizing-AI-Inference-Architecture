import { useQuery } from "@tanstack/react-query";

import { getHealth } from "@/lib/api";

export function StatusIndicator({ verbose = false }: { verbose?: boolean }) {
  const health = useQuery({
    queryKey: ["api-health"],
    queryFn: ({ signal }) => getHealth(signal),
    refetchInterval: 30_000,
    retry: 1,
  });
  const state = health.isPending ? "checking" : health.isSuccess ? "online" : "unreachable";
  return (
    <span className="status-indicator" role="status" aria-live="polite">
      <span className={`status-dot status-dot-${state}`} aria-hidden="true" />
      {verbose ? `Backend ${state}` : state}
    </span>
  );
}
