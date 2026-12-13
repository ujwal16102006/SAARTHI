import { NurseHandoffView } from "@/components/nurse/NurseHandoffView";
import { enforceStaffRoute } from "@/lib/serverAuth";

export const dynamic = "force-dynamic";

export default async function NursePage() {
  const user = await enforceStaffRoute({ pathname: "/nurse" });
  return <NurseHandoffView initialUser={user} />;
}
