// [JS 1] ASK THE SERVER
// Objective: one small function for every request. `fetch` sends the request, and
// `await` pauses this function (not the whole page) until the answer arrives.
async function getJSON(path, params = {}) {
  const query = new URLSearchParams(params).toString();   // {disease: "dengue"} becomes "disease=dengue"
  const response = await fetch(query ? `${path}?${query}` : path);
  let data;
  try {
    data = await response.json();
  } catch (error) {
    throw new Error("The server did not answer with JSON. Is app.py running?");
  }
  if (!response.ok) {
    throw new Error(data.error || `The request failed (code ${response.status}).`);   // our API always sends {"error": "..."}
  }
  return data;
}
