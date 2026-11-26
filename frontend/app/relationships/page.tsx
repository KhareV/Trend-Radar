import RelationshipExplorer from "./RelationshipExplorer";

export default function RelationshipsPage() {
  if (process.env.NEXT_PUBLIC_TR_V2_ENABLED !== "1" || process.env.NEXT_PUBLIC_TR_V2_RELATIONSHIPS !== "1") return <section className="space-y-3"><h1 className="text-2xl font-semibold">Relationship intelligence unavailable</h1><p>Relationship intelligence is disabled. No relationship data has been requested.</p></section>;
  return <RelationshipExplorer />;
}
