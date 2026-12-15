import GameRoom from "./game-room";

// gameId is unknown at build time; allow this segment to block on
// request-time params instead of prerendering (Next.js 16).
export const instant = false;

export default async function GameRoomPage({
  params,
}: {
  params: Promise<{ gameId: string }>;
}) {
  const { gameId } = await params;
  return <GameRoom gameId={decodeURIComponent(gameId)} />;
}
