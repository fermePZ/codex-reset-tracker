import { generateKeyPairSync, sign } from "node:crypto";

export function credentials(chat) {
  const { publicKey, privateKey } = generateKeyPairSync("ed25519");
  return {
    publicKey: publicKey.export({ type: "spki", format: "der" }).toString("hex"),
    signature: sign(null, Buffer.from("codex-status/v1/" + chat), privateKey).toString("hex"),
  };
}
