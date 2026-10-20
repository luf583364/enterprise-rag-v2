import { requestIdentityJson } from "@/api/identity";
import type { ForeignTradeResponse } from "@shared/foreignTrade";

export const foreignTradeApi = {
  snapshot: (signal?: AbortSignal) => requestIdentityJson<ForeignTradeResponse>(
    "/api/data/foreign-trade/snapshot", { signal },
  ),
};
