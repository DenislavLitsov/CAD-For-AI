// Opt into a software OpenGL driver only in the isolated Electron tests.
// The application never reads this switch and normal launches keep their own graphics selection.
function graphicsArgs(env = process.env) {
  return env.CADFORAI_TEST_SOFTWARE_GL === "1" ? ["--use-gl=angle", "--use-angle=swiftshader"] : [];
}

module.exports = { graphicsArgs };
