package mtb.client.api;

/** Use a fixed public message. Credentials, chat and stack traces stay out of reports. */
public final class ClientFailure extends RuntimeException {
    private static final long serialVersionUID = 1L;
    public final String code;

    public ClientFailure(String code, String message) {
        super(message);
        this.code = code;
    }
}
