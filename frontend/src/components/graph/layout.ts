// Hand-tuned left-to-right layout: sources on the left, end services on the right.
export const defaultLayout: Record<string, { x: number; y: number }> = {
  sub_a: { x: 0, y: 195 }, sub_b: { x: 0, y: 600 },
  traffic: { x: 340, y: 0 }, tower_a: { x: 340, y: 130 }, tower_b: { x: 340, y: 260 },
  pump_4: { x: 340, y: 390 }, pump_5: { x: 340, y: 520 }, data_center: { x: 340, y: 770 },
  erc: { x: 680, y: 195 }, wtp: { x: 680, y: 430 },
  hosp_a: { x: 1020, y: 520 }, hosp_b: { x: 1020, y: 720 },
}
