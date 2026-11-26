import { NextResponse } from "next/server";
const denied = () => NextResponse.json({ detail: { schema_version: "P20_V1", code: "OPS_DISABLED" } }, { status: 403, headers: { "Cache-Control": "no-store" } });
export const GET = denied;
export const POST = denied;
export const PUT = denied;
export const PATCH = denied;
export const DELETE = denied;
export const OPTIONS = denied;
export const HEAD = denied;
