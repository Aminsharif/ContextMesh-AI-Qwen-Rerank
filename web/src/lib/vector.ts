export interface VectorStats {
  totalVectors: number;
  dimension: number;
  collection: string;
}

export function getVectorStats(): VectorStats {
  return {
    totalVectors: 0,
    dimension: 1536,
    collection: "default",
  };
}
