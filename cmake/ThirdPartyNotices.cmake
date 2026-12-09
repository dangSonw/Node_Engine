# Notices for native game binaries that ship independently of the editor.
function(node_engine_notice source name)
  add_custom_command(TARGET node_audio_assets POST_BUILD
    COMMAND ${CMAKE_COMMAND} -E make_directory "${CMAKE_CURRENT_BINARY_DIR}/licenses"
    COMMAND ${CMAKE_COMMAND} -E copy_if_different "${CMAKE_CURRENT_SOURCE_DIR}/${source}"
            "${CMAKE_CURRENT_BINARY_DIR}/licenses/${name}" VERBATIM)
endfunction()
node_engine_notice("LICENSE" "NodeEngine.txt")
node_engine_notice("deps/flecs-4.1.6/LICENSE" "Flecs.txt")
node_engine_notice("deps/glm-1.0.1/copying.txt" "GLM.txt")
node_engine_notice("deps/fastgltf-0.9.1/LICENSE.md" "fastgltf.txt")
node_engine_notice("deps/recastnavigation-1.6.0/License.txt" "Recast.txt")
node_engine_notice("packaging/windows/licenses/nlohmann-json.txt" "nlohmann-json.txt")
node_engine_notice("packaging/windows/licenses/simdjson.txt" "simdjson.txt")
node_engine_notice("runtime/shaders/LICENSE" "SDL-gpu-examples.txt")
if(WIN32)
  node_engine_notice("deps/SDL3_image-3.4.8/LICENSE.txt" "SDL_image.txt")
  node_engine_notice("deps/SDL3_mixer-3.2.4/LICENSE.txt" "SDL_mixer.txt")
endif()
