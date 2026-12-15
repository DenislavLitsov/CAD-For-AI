import { buildTree, type Triangles } from "./triangleTree.ts";

self.onmessage = ({ data }: MessageEvent<Triangles>) => {
  const tree = buildTree(data);
  self.postMessage(tree, { transfer: [tree.order.buffer, tree.bounds.buffer] });
};
