package com.treepeople.leapmindtts.controller;

import com.fasterxml.jackson.databind.JsonNode;
import com.treepeople.leapmindtts.pojo.result.ApiResponse;
import com.treepeople.leapmindtts.service.practice.AdaptivePracticeService;
import jakarta.servlet.http.HttpServletRequest;
import lombok.RequiredArgsConstructor;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.http.HttpStatus;

@RestController
@RequiredArgsConstructor
@RequestMapping("/api/practice/adaptive/sessions")
public class AdaptivePracticeController {
    private final AdaptivePracticeService service;
    @ExceptionHandler(ResponseStatusException.class)
    public org.springframework.http.ResponseEntity<ApiResponse<Void>> handleStatus(ResponseStatusException e) {
        return org.springframework.http.ResponseEntity.status(e.getStatusCode()).body(ApiResponse.error(e.getStatusCode().value(),e.getReason()));
    }
    private long user(HttpServletRequest request) {
        if(request.getAttribute("userId") instanceof Long id) return id;
        throw new ResponseStatusException(HttpStatus.UNAUTHORIZED);
    }
    @PostMapping public ApiResponse<JsonNode> create(HttpServletRequest r,@RequestBody JsonNode goal) { return ApiResponse.success(service.create(user(r),goal)); }
    @GetMapping("/{id}") public ApiResponse<JsonNode> get(HttpServletRequest r,@PathVariable String id) { return ApiResponse.success(service.get(user(r),id)); }
    @PostMapping("/{id}/next") public ApiResponse<JsonNode> next(HttpServletRequest r,@PathVariable String id,@RequestParam int turn) { return ApiResponse.success(service.next(user(r),id,turn,r)); }
    @PostMapping("/{id}/submit") public ApiResponse<JsonNode> submit(HttpServletRequest r,@PathVariable String id,@RequestParam int turn,@RequestBody PracticeController.SubmitAnswerRequest answer) { return ApiResponse.success(service.submit(user(r),id,turn,answer,r)); }
    @PostMapping("/{id}/complete") public ApiResponse<JsonNode> complete(HttpServletRequest r,@PathVariable String id) { return ApiResponse.success(service.complete(user(r),id,r)); }
}
