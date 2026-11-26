/** The disabled frontend never proxies an active assistant request to a backend. */
function disabled() {
  return Response.json(
    { detail: { schema_version: "P19_V1", code: "ASSISTANT_DISABLED" } },
    { status: 403, headers: { "Cache-Control": "no-store" } },
  );
}

export { disabled as GET, disabled as POST, disabled as PUT, disabled as PATCH, disabled as DELETE, disabled as OPTIONS, disabled as HEAD };
