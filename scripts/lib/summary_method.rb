# Which way a summary is rebuilt: :local (raw tracks, Whisper and Claude) or :gemini (uploads the published mp3).
module SummaryMethod
  class Unusable < StandardError; end

  Choice = Struct.new(:name, :reason)

  NEEDS = { local: 'AUTOCUT_DIR', gemini: 'GEMINI_API_KEY' }.freeze

  # Local if there is a recording, i.e. the Logic Pro project of the episode, and Gemini if there is none.
  # A recording that cannot be used raises, here or later on: it never makes the audio go to Gemini.
  def self.choose(project:, requested: nil, take: nil, env: ENV)
    # A link to a drive that is not mounted is a recording too.
    recorded = File.exist?(project) || File.symlink?(project)
    name = requested || (recorded ? :local : :gemini)
    reason = if requested then "--#{requested} was given"
             elsif recorded then "there is a recording, #{File.basename(project)}"
             else "there is no recording, #{File.basename(project)}"
             end

    raise Unusable, "--local needs a recording, but #{project} does not exist" if name == :local && !recorded
    raise Unusable, "--take chooses a raw track, but Gemini would be used (#{reason})" if name == :gemini && take
    if env[NEEDS[name]].to_s.empty?
      hint = name == :local && !requested ? ', or pass --gemini to upload the published mp3 instead' : ''
      raise Unusable, "#{reason}, but #{NEEDS[name]} is not set; set it (environment or .env)#{hint}"
    end
    Choice.new(name, reason)
  end

  # The output of rebuild-summary to embed: the requested one, or else the local one if there is any.
  def self.result_path(out_dir, episode_number, requested = nil)
    paths = %i[local gemini].to_h { |name| [name, "#{out_dir}/#{episode_number}_#{name}.json"] }
    return paths.values.find { |path| File.exist?(path) } unless requested
    raise Unusable, "#{paths[requested]} does not exist" unless File.exist?(paths[requested])
    paths[requested]
  end
end
