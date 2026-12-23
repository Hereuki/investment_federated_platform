// The model route line shown above the Send button before a question is sent (web.md,
// section 7). `region` is me.region ("EU" or "US"). Change the wording here only.

export const modelRouteLines = {
  localLlama: (region: string) =>
    `Your question will be answered by the local model, inside the ${region} cell. Nothing leaves the cell.`,
  localStub: (region: string) =>
    `Your question will be answered by the built-in stand-in model, inside the ${region} cell. No real language model is running.`,
  hosted: () =>
    "Your question and the public facts used will be sent to the hosted model, outside this cell. This context holds only public, global data.",
  both: (region: string) =>
    `Depending on the agent chosen, your question goes to the local model inside the ${region} cell or to the hosted model outside it. Choose an agent to know before sending.`,
  none: () => "No language model is permitted for this data here. A question would be refused.",
};
