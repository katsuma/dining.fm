# Run with: ruby tests/summary_method_test.rb
# No database and no network: the scripts are only run up to the choice of the method.

require 'minitest/autorun'
require 'open3'
require 'tmpdir'
require_relative '../scripts/lib/summary_method'

class SummaryMethodTest < Minitest::Test
  BOTH = { 'AUTOCUT_DIR' => '/work', 'GEMINI_API_KEY' => 'key' }.freeze

  def setup
    @dir = Dir.mktmpdir
    @project = "#{@dir}/7.logicx"
  end

  def teardown
    FileUtils.remove_entry(@dir)
  end

  def choose(env: BOTH, **options)
    SummaryMethod.choose(project: @project, env: env, **options)
  end

  def test_the_recording_decides_and_the_reason_is_told
    assert_equal :gemini, choose.name
    assert_match(/no recording/, choose.reason)
    Dir.mkdir(@project)
    assert_equal :local, choose.name
    assert_match(/7\.logicx/, choose.reason)
  end

  def test_an_explicit_choice_wins
    Dir.mkdir(@project)
    assert_equal :gemini, choose(requested: :gemini).name
    assert_equal :local, choose(requested: :local).name
  end

  def test_local_without_a_recording_does_not_become_gemini
    assert_raises(SummaryMethod::Unusable) { choose(requested: :local) }
  end

  def test_a_recording_on_a_missing_drive_does_not_become_gemini
    File.symlink("#{@dir}/gone.logicx", @project)
    assert_equal :local, choose.name
  end

  def test_a_missing_setting_does_not_change_the_method
    error = assert_raises(SummaryMethod::Unusable) { choose(env: { 'AUTOCUT_DIR' => '/work' }) }
    assert_match(/GEMINI_API_KEY/, error.message)
    Dir.mkdir(@project)
    error = assert_raises(SummaryMethod::Unusable) { choose(env: { 'GEMINI_API_KEY' => 'key', 'AUTOCUT_DIR' => '' }) }
    assert_match(/AUTOCUT_DIR.*--gemini/, error.message)
  end

  def test_a_take_is_refused_where_it_would_be_ignored
    assert_raises(SummaryMethod::Unusable) { choose(take: 2) }
    Dir.mkdir(@project)
    assert_equal :local, choose(take: 2).name
    assert_raises(SummaryMethod::Unusable) { choose(take: 2, requested: :gemini) }
  end

  def test_the_local_result_is_embedded_first
    path = ->(*requested) { SummaryMethod.result_path(@dir, 7, *requested) }
    assert_nil path.call
    File.write("#{@dir}/7_gemini.json", '{}')
    assert_equal "#{@dir}/7_gemini.json", path.call
    assert_raises(SummaryMethod::Unusable) { path.call(:local) }
    File.write("#{@dir}/7_local.json", '{}')
    assert_equal "#{@dir}/7_local.json", path.call
    assert_equal "#{@dir}/7_gemini.json", path.call(:gemini)
  end

  # From an empty directory, so that no .env is read; the proxy makes any request fail at once.
  def rebuild(*arguments, **env)
    File.write("#{@dir}/7.mp3", '')
    env = { 'MP3_DIR' => @dir, 'OUT_DIR' => @dir, 'http_proxy' => 'http://127.0.0.1:9', 'https_proxy' => 'http://127.0.0.1:9',
            'AUTOCUT_DIR' => nil, 'GEMINI_API_KEY' => nil, 'POSTGRES_URL' => nil }.merge(env.transform_keys(&:to_s))
    Open3.capture2e(env, File.expand_path('../scripts/rebuild-summary', __dir__), '7', '--dry-run', *arguments, chdir: @dir)
  end

  def test_the_script_stops_before_anything_is_sent
    output, status = rebuild
    refute status.success?
    assert_match(/no recording.*GEMINI_API_KEY is not set/, output)
    Dir.mkdir(@project)
    output, status = rebuild(GEMINI_API_KEY: 'key')
    refute status.success?
    assert_match(/AUTOCUT_DIR is not set/, output)
  end

  def test_the_script_refuses_unclear_options
    [['--local', '--gemini'], ['--locl'], ['8'], ['--take', 'x']].each do |arguments|
      output, status = rebuild(*arguments, GEMINI_API_KEY: 'key', AUTOCUT_DIR: @dir)
      refute status.success?, arguments.inspect
      refute_match(/Method:/, output)
    end
  end
end
