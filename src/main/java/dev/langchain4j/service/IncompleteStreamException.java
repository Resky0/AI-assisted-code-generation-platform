package dev.langchain4j.service;

/** A stream that ended without a usable final answer. */
public final class IncompleteStreamException extends RuntimeException {
    public IncompleteStreamException(boolean lengthLimit) {
        super(lengthLimit ? "模型已达到输出上限，代码不完整。请缩小需求后重试。"
                : "模型未返回有效内容，请重试或更换模型。");
    }
}
