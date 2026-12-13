import { ReceptionDeskView } from "@/components/reception/ReceptionDeskView";
import { enforceStaffRoute } from "@/lib/serverAuth";

export const dynamic = "force-dynamic";

export default async function ReceptionPage() {
  const user = await enforceStaffRoute({ pathname: "/reception" });
  return <ReceptionDeskView initialUser={user} />;
}
