import { AuditExplorerView } from "@/components/audit/AuditExplorerView";
import { enforceStaffRoute } from "@/lib/serverAuth";

export const dynamic = "force-dynamic";

export default async function AuditPage() {
  const user = await enforceStaffRoute({ pathname: "/audit" });
  return <AuditExplorerView initialUser={user} />;
}
