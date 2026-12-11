set(imgui_src "${CMAKE_CURRENT_SOURCE_DIR}/deps/imgui-1.93.1")
set(gizmo_src "${CMAKE_CURRENT_SOURCE_DIR}/deps/ImGuizmo-5b473bc")
add_library(node_gizmo STATIC
  "${imgui_src}/imgui.cpp" "${imgui_src}/imgui_draw.cpp"
  "${imgui_src}/imgui_widgets.cpp" "${imgui_src}/imgui_tables.cpp"
  "${imgui_src}/backends/imgui_impl_sdl3.cpp" "${imgui_src}/backends/imgui_impl_sdlgpu3.cpp"
  "${gizmo_src}/src/ImGuizmo.cpp")
target_include_directories(node_gizmo PUBLIC "${imgui_src}" "${imgui_src}/backends" "${gizmo_src}/src")
target_link_libraries(node_gizmo PRIVATE SDL3::SDL3)
add_custom_command(TARGET node_view_assets POST_BUILD
  COMMAND ${CMAKE_COMMAND} -E make_directory "${CMAKE_CURRENT_BINARY_DIR}/licenses"
  COMMAND ${CMAKE_COMMAND} -E copy_if_different "${imgui_src}/LICENSE.txt" "${CMAKE_CURRENT_BINARY_DIR}/licenses/imgui.txt"
  COMMAND ${CMAKE_COMMAND} -E copy_if_different "${gizmo_src}/LICENSE" "${CMAKE_CURRENT_BINARY_DIR}/licenses/ImGuizmo.txt")
target_sources(node_display PRIVATE runtime/src/scene_gizmo.cpp runtime/src/imgui_layer.cpp runtime/src/play_settings.cpp)
target_link_libraries(node_display PRIVATE node_gizmo)
