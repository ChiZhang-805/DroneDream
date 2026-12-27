import assert from "node:assert/strict";
import { createHash, createPublicKey, verify } from "node:crypto";
import { createReadStream, readFileSync, writeFileSync } from "node:fs";

// Tauri changes this marker when bundling. Do it before SignPath signs the PE.
function prepareNsis(application) {
  const image = readFileSync(application);
  const prefix = "__TAURI_BUNDLE_TYPE_VAR_";
  const offset = image.indexOf(prefix);
  assert.equal(image.subarray(0, 2).toString(), "MZ");
  assert(offset >= 0 && offset === image.lastIndexOf(prefix), "Expected one bundle marker");
  assert.equal(image.indexOf(prefix + "UNK"), offset, "Expected an unbundled application");
  image.write("NSS", offset + prefix.length, "ascii");
  writeFileSync(application, image);
}

function decode(value) {
  const bytes = Buffer.from(value, "base64");
  assert.equal(bytes.toString("base64"), value, "Invalid signature encoding");
  return bytes;
}

// Verify both Minisign signatures using the desktop client's public key.
async function verifyUpdater(installer) {
  const config = JSON.parse(readFileSync(new URL("../src/tauri.conf.json", import.meta.url), "utf8"));
  const publicKey = decode(decode(config.plugins.updater.pubkey).toString().split(/\r?\n/)[1]);
  const lines = decode(readFileSync(installer + ".sig", "utf8").trim()).toString().trimEnd().split(/\r?\n/);
  assert.equal(lines.length, 4);
  assert(lines[0].startsWith("untrusted comment: ") && lines[2].startsWith("trusted comment: "));
  const packet = decode(lines[1]);
  assert.equal(publicKey.length, 42);
  assert.equal(publicKey.subarray(0, 2).toString(), "Ed");
  assert.equal(packet.length, 74);
  assert.equal(packet.subarray(0, 2).toString(), "ED");
  assert(packet.subarray(2, 10).equals(publicKey.subarray(2, 10)), "Wrong updater key ID");
  const key = createPublicKey({
    format: "jwk",
    key: { kty: "OKP", crv: "Ed25519", x: publicKey.subarray(10).toString("base64url") },
  });
  const signature = packet.subarray(10);
  const comment = Buffer.from(lines[2].slice("trusted comment: ".length));
  assert(verify(null, Buffer.concat([signature, comment]), key, decode(lines[3])), "Invalid trusted comment");
  const hash = createHash("blake2b512");
  for await (const chunk of createReadStream(installer)) hash.update(chunk);
  assert(verify(null, hash.digest(), key, signature), "Updater signature does not match installer");
}

const [, , action, file] = process.argv;
if (action === "prepare") prepareNsis(file);
else if (action === "verify") await verifyUpdater(file);
else throw new Error("Expected prepare <application> or verify <installer>");
